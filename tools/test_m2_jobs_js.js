/* Node harness for the M2 /jobs/remote-rn/ data contract, filter matrix,
 * sorting, URL state and employer-question generator.
 *
 * Loads the real published payload (data/jobs/published/remote-rn.json, 38
 * roles / 10 employers) and the real dated samples, then exercises the pure
 * helpers exported by site/static/jobs/remote-rn.js. No browser required.
 */
"use strict";
const fs = require("fs");
const path = require("path");

const ROOT = path.resolve(__dirname, "..");
const api = require(path.join(ROOT, "site", "static", "jobs", "remote-rn.js"));
const payload = JSON.parse(fs.readFileSync(path.join(ROOT, "data", "jobs", "published", "remote-rn.json"), "utf8"));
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
  const ok = jobs.length === 38 && employers === 10 && missing.length === 0 && leaked.length === 0 &&
    jobs.every((j) => /^https:\/\//.test(j.canonical_url) && /^https:\/\//.test(j.apply_url) && !isNaN(Date.parse(j.valid_until)));
  add("R01", "real_payload_shape_38_jobs_10_employers_no_internal_fields", ok, `jobs=${jobs.length} employers=${employers} missing=${missing.length} leaked=${leaked.length}`);
}

// R02 base license buckets on real data; preferred is independent, not exclusive
{
  const counts = {};
  jobs.forEach((j) => { const b = api.licenseBucket(j); counts[b] = (counts[b] || 0) + 1; });
  const preferred = jobs.filter((j) => api.compactPreferred(j));
  const j167 = jobs.find((j) => j.source_job_id === "1676761");
  const j212 = jobs.find((j) => j.source_job_id === "JR212506");
  const ok = counts.required === 4 && counts.accepted === 22 && counts.unclear === 12 && !counts.preferred &&
    preferred.length === 2 && api.compactPreferred(j167) && api.compactPreferred(j212) &&
    api.licenseBucket(j167) === "accepted" && api.licenseBucket(j212) === "unclear" &&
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
  const ok = accepted.length === 22 && required.length === 4 && preferred.length === 2 && unclear.length === 12 &&
    ids(accepted).indexOf("1676761") !== -1 && ids(unclear).indexOf("JR212506") !== -1 &&
    preferred.every((j) => api.compactPreferred(j) === true) &&
    eqSet(preferredIds, ["1676761", "JR212506"]) &&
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
  const ok = req.length === 10 && free.length === 1 && ns.length === 27 &&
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
  const ok = counts.required_in_state === 13 && counts.restricted_states === 6 && counts.restricted_to_posting_locations === 4 && counts.not_stated === 15 &&
    anyStateMatched.length === 0 && la.length > 0 && la.every((j) => api.allowedStatesFor(j, cfg).states.indexOf("LA") !== -1);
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
  const ok = !!ae && ae.mode === "all_except" && ae.states.indexOf("CA") !== -1 && ae.states.indexOf("AK") === -1 && ae.states.indexOf("TX") !== -1 &&
    nlcJobs.length >= 2 && nlcAllowed.every((a) => a.mode === "nlc" && a.states.length === nlcActive.length) &&
    !!ex && ex.mode === "explicit" && eqSet(ex.states, ["CA", "NV"]) &&
    api.allowedStatesFor(fake, cfg).mode === "unknown" && api.stateMatches(fake, "TX", cfg) === false;
  add("R06", "state_modes_explicit_all_except_nlc_and_location_label_never_implies_residence", ok,
    `all_except=${ae ? ae.states.length : 0} nlcJobs=${nlcJobs.length} explicit=${ex ? ex.states.join("+") : ""}`);
}

// R07 timezone buckets real distribution
{
  const counts = {};
  jobs.forEach((j) => { const b = api.timezoneBucket(j.work_timezone); counts[b] = (counts[b] || 0) + 1; });
  const ok = counts.not_stated === 19 && counts.central === 5 && counts.pacific === 4 && counts.eastern === 5 &&
    counts.multiple === 4 && counts.other === 1 && !counts.mountain;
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
    ["case_management", "utilization_review"].indexOf(j.role_family) !== -1 && ["central", "eastern"].indexOf(api.timezoneBucket(j.work_timezone)) !== -1);
  const ok = eqSet(ids(lic), ids(licUnion)) && lic.length === 26 && eqSet(ids(combo), ids(comboExpected)) && eqSet(ids(triple), ids(tripleExpected));
  add("R08", "or_within_group_and_across_groups", ok, `lic=${lic.length} combo=${combo.length} triple=${triple.length}`);
}

// R09 search matches title and employer only, case-insensitive
{
  const byEmp = api.filterJobs(jobs, st({ q: "centene" }), cfg);
  const byTitle = api.filterJobs(jobs, st({ q: "TRIAGE" }), cfg);
  const noMatch = api.filterJobs(jobs, st({ q: "zzzz-nope" }), cfg);
  const expectedEmp = jobs.filter((j) => (j.title + " " + j.employer_name).toLowerCase().indexOf("centene") !== -1);
  const expectedTitle = jobs.filter((j) => (j.title + " " + j.employer_name).toLowerCase().indexOf("triage") !== -1);
  const ok = byEmp.length === 18 && eqSet(ids(byEmp), ids(expectedEmp)) && eqSet(ids(byTitle), ids(expectedTitle)) && byTitle.length > 0 && noMatch.length === 0;
  add("R09", "search_matches_title_and_employer_case_insensitive", ok, `centene=${byEmp.length} triage=${byTitle.length} none=${noMatch.length}`);
}

// R10 filter options only include values with data; exclusive groups sum to 38,
// license group counts base + preferred independently (sum may exceed 38)
{
  const opts = api.buildFilterOptions(jobs);
  const groups = ["tz", "weekend", "role", "exp", "residence"];
  const bad = [];
  groups.forEach((g) => {
    const sum = opts[g].reduce((n, o) => n + o.count, 0);
    if (sum !== jobs.length) bad.push(g + ":" + sum);
    opts[g].forEach((o) => { if (!o.count) bad.push(g + ":" + o.value + "=0"); });
  });
  const licByValue = {};
  opts.license.forEach((o) => { licByValue[o.value] = o.count; if (!o.count) bad.push("license:" + o.value + "=0"); });
  const licSum = opts.license.reduce((n, o) => n + o.count, 0);
  if (opts.license.length !== 4) bad.push("license:len=" + opts.license.length);
  if (licByValue.required !== 4 || licByValue.accepted !== 22 || licByValue.preferred !== 2 || licByValue.unclear !== 12) {
    bad.push("license:counts=" + JSON.stringify(licByValue));
  }
  if (licSum !== 40 || licSum <= jobs.length) bad.push("license:sum=" + licSum);
  if (opts.specialty.some((o) => !o.count) || opts.employer.some((o) => !o.count)) bad.push("specialty/employer zero");
  const empSum = opts.employer.reduce((n, o) => n + o.count, 0);
  const ok = bad.length === 0 && opts.employer.length === 10 && empSum === 38 && opts.license.length === 4 && opts.weekend.length === 3 &&
    opts.tz.every((o) => o.value !== "mountain");
  add("R10", "filter_options_real_counts_and_license_sum_may_exceed_total", ok, bad.length ? bad.join(",") : `employers=${opts.employer.length} license=${JSON.stringify(licByValue)} licenseSum=${licSum}`);
}

// R11 URL query parsing ignores invalid values, round-trips valid state
{
  const bad = api.parseQuery("?license=hacked&tz=central&tz=central&weekend=required,not_stated&role=bogus&state=zz&sort=evil&q=" + "x".repeat(120) + "&unknown=1");
  const p1 = api.parseQuery("?license=accepted,preferred&tz=central&state=la&q=case%20manager&sort=posted&employer=Centene");
  const q = api.toQuery(p1);
  const p2 = api.parseQuery(q);
  const ok = bad.license.length === 0 && bad.tz.length === 1 && bad.weekend.length === 2 && bad.role.length === 0 && bad.state === "" &&
    bad.sort === "verified" && bad.q.length === 80 &&
    p1.state === "LA" && p1.q === "case manager" && p1.sort === "posted" && p1.license.length === 2 &&
    JSON.stringify(p1) === JSON.stringify(p2) && api.toQuery(api.defaultState()) === "" && api.parseQuery("") !== null;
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
  const ok = verified.length === 38 && posted.length === 38 && mono(verified, "last_verified_at") && mono(posted, "posted_at") &&
    sv === "3,1,2,4" && sp === "2,4,3,1" && unmutated;
  add("R12", "sort_verified_and_posted_with_unknown_last_and_no_mutation", ok, `verified=${sv} posted=${sp}`);
}

// R13 employer questions only for real gaps; accepted+preferred gets no contradictory license question
{
  const unclearJob = jobs.find((j) => j.source_job_id === "JR212506");
  const acceptedPref = jobs.find((j) => j.source_job_id === "1676761");
  const unclearOnly = jobs.find((j) => api.licenseBucket(j) === "unclear" && !api.compactPreferred(j));
  const qU = api.questionsFor(unclearOnly).map((q) => q.key);
  const qPref = api.questionsFor(unclearJob).map((q) => q.key);
  const qAccPref = api.questionsFor(acceptedPref).map((q) => q.key);
  const conflictQ = api.questionsFor({ compact_rule: "required", compact_conflict: true });
  const complete = {
    compact_rule: "required", compact_preferred: false, compact_conflict: false, residence_rule: "required_in_state",
    residence_scope: "listed_states", residence_parse_status: "parsed", allowed_residence_state_codes: ["TX"],
    excluded_residence_state_codes: [], residence_restrictions_text: "", allowed_residence_states: "TX",
    weekend_rule: "required", work_timezone: "Central Time", shift_text: "Monday-Friday 8am-5pm",
    required_experience: "3 years RN experience", travel: "None", patient_states: "Texas", salary_text: "USD $80,000 - $90,000 per year"
  };
  const gap = api.questionsFor({
    compact_rule: "unclear", compact_preferred: false, compact_conflict: false, residence_rule: "not_stated",
    weekend_rule: "unclear", work_timezone: "not stated", shift_text: "", required_experience: "", travel: "unknown",
    patient_states: "unknown", salary_text: "unknown"
  });
  const texts = gap.map((q) => q.text);
  const ok = qU.indexOf("license_unclear") !== -1 && qU.indexOf("license_preferred") === -1 &&
    qPref.indexOf("license_unclear") !== -1 && qPref.indexOf("license_preferred") === -1 &&
    qAccPref.indexOf("license_unclear") === -1 && qAccPref.indexOf("license_preferred") === -1 &&
    conflictQ.some((q) => q.key === "license_conflict") && api.questionsFor(complete).length === 0 &&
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
  const ns = api.filterJobs(jobs, st({ exp: ["not_stated"] }), cfg);
  const ok = counts.le1 === 2 && counts.y2_4 === 30 && counts.y5plus === 6 && (counts.not_stated || 0) === 0 &&
    unknown.length === (counts.not_stated || 0) && ns.length === unknown.length &&
    le1.every((j) => api.minYears(j.required_experience) !== null && api.minYears(j.required_experience) <= 1) &&
    y24.every((j) => { const y = api.minYears(j.required_experience); return y !== null && y >= 2 && y <= 4; }) &&
    y5.every((j) => { const y = api.minYears(j.required_experience); return y !== null && y >= 5; }) &&
    le1.length + y24.length + y5.length + ns.length === jobs.length &&
    api.minYears("2\u20134 years of experience") === 2 && api.minYears("5+ years") === 5 && api.minYears("no years stated") === null;
  add("R14", "experience_buckets_unknown_never_matches_numeric_filter", ok, JSON.stringify(counts));
}

// R15 OR union property across every single-group option on real data
{
  let failures = [];
  const opts = api.buildFilterOptions(jobs);
  const fns = {
    license: (j, v) => api.licenseMatches(j, [v]),
    tz: (j) => api.timezoneBucket(j.work_timezone),
    weekend: api.weekendBucket,
    role: (j) => j.role_family,
    exp: api.experienceBucket,
    residence: api.residenceKey
  };
  Object.keys(fns).forEach((g) => {
    const vals = opts[g].map((o) => o.value);
    const union = api.filterJobs(jobs, st({ [g]: vals }), cfg);
    if (union.length !== jobs.length) failures.push(g + ":union=" + union.length);
    vals.forEach((v) => {
      const got = api.filterJobs(jobs, st({ [g]: [v] }), cfg);
      const want = g === "license" ? jobs.filter((j) => fns.license(j, v)) : jobs.filter((j) => fns[g](j) === v);
      if (!eqSet(ids(got), ids(want))) failures.push(g + ":" + v);
      const opt = opts[g].find((o) => o.value === v);
      if (!opt || opt.count !== got.length) failures.push(g + ":" + v + ":count");
    });
  });
  const emp = api.filterJobs(jobs, st({ employer: ["Centene Corporation"] }), cfg);
  if (emp.length !== 18) failures.push("employer:Centene=" + emp.length);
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

// R18 real snapshot counts: accepted 22, preferred 2, unclear 12, required 4; allowed sum > total
{
  const c = {};
  jobs.forEach((j) => { const b = api.licenseBucket(j); c[b] = (c[b] || 0) + 1; });
  const pref = jobs.filter((j) => api.compactPreferred(j)).length;
  const ok = c.accepted === 22 && pref === 2 && c.unclear === 12 && c.required === 4 &&
    (c.required + c.accepted + pref + c.unclear) === 40 && (c.required + c.accepted + pref + c.unclear) > jobs.length;
  add("R18", "snapshot_license_counts_accepted_22_preferred_2_unclear_12", ok, JSON.stringify(Object.assign({}, c, { preferred: pref })));
}

// R19 Centene 1676761 appears in both Accepted and Preferred, once in combined results
{
  const j167 = jobs.find((j) => j.source_job_id === "1676761");
  const acc = api.filterJobs(jobs, st({ license: ["accepted"] }), cfg).map((j) => j.source_job_id);
  const pref = api.filterJobs(jobs, st({ license: ["preferred"] }), cfg).map((j) => j.source_job_id);
  const both = api.filterJobs(jobs, st({ license: ["accepted", "preferred"] }), cfg).map((j) => j.source_job_id);
  const ok = acc.indexOf("1676761") !== -1 && pref.indexOf("1676761") !== -1 &&
    both.filter((x) => x === "1676761").length === 1 && new Set(both).size === both.length &&
    api.licenseBucket(j167) === "accepted" && api.compactPreferred(j167) === true &&
    api.jobRuleLabel(j167) === "Compact license accepted";
  add("R19", "job_1676761_matches_accepted_and_preferred_without_duplicate", ok, `acc=${acc.length} pref=${pref.length} both=${both.length}`);
}

// R20 JR212506 keeps base unclear and matches Preferred
{
  const j = jobs.find((x) => x.source_job_id === "JR212506");
  const pref = api.filterJobs(jobs, st({ license: ["preferred"] }), cfg).map((x) => x.source_job_id);
  const unclear = api.filterJobs(jobs, st({ license: ["unclear"] }), cfg).map((x) => x.source_job_id);
  const accepted = api.filterJobs(jobs, st({ license: ["accepted"] }), cfg).map((x) => x.source_job_id);
  const ok = api.licenseBucket(j) === "unclear" && api.compactPreferred(j) === true &&
    pref.indexOf("JR212506") !== -1 && unclear.indexOf("JR212506") !== -1 && accepted.indexOf("JR212506") === -1 &&
    api.jobRuleLabel(j) === "Compact wording unclear" && api.preferredLabel(j) === "Compact preferred (not required)";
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
    idList.indexOf("1676761") !== -1 && idList.indexOf("JR212506") !== -1 &&
    list.length === jobs.filter((j) => ["accepted", "unclear"].indexOf(api.licenseBucket(j)) !== -1 || api.compactPreferred(j)).length &&
    api.filterJobs(jobs, st({ license: ["conflict"] }), cfg).length === 0;
  add("R22", "license_options_or_with_preferred_no_duplicates", ok, `len=${list.length}`);
}

// R23 cross-field AND with accepted + work time zone includes accepted+preferred role
{
  const combo = api.filterJobs(jobs, st({ license: ["accepted"], tz: ["central"] }), cfg);
  const brute = jobs.filter((j) => api.licenseBucket(j) === "accepted" && api.timezoneBucket(j.work_timezone) === "central");
  const ok = eqSet(ids(combo), ids(brute)) && ids(combo).indexOf("1676761") !== -1 && combo.length === brute.length;
  add("R23", "cross_field_and_includes_1676761_in_accepted_central", ok, `n=${combo.length}`);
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

// R29 regional restriction preserved on El Paso role (TX area note)
{
  const job = jobs.find((j) => j.source_job_id === "102882853232");
  const short = api.residenceShort(job);
  const a = api.allowedStatesFor(job, cfg);
  const ok = /El Paso area/.test(short) && /not all of TX/.test(short) && api.stateMatches(job, "TX", cfg) &&
    !api.stateMatches(job, "CA", cfg) && /El Paso area/.test(a.restrictions) &&
    /El Paso area/.test(job.residence_evidence);
  add("R29", "el_paso_region_limit_shown_and_tx_matches_with_warning", ok, short);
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

// R31 license question appears only for unclear base; none for accepted+preferred
{
  const unclearJobs = jobs.filter((j) => api.licenseBucket(j) === "unclear");
  const withLicenseQ = unclearJobs.filter((j) => api.questionsFor(j).some((q) => q.key === "license_unclear"));
  const acceptedJobs = jobs.filter((j) => api.licenseBucket(j) === "accepted");
  const acceptedWithLicenseQ = acceptedJobs.filter((j) => api.questionsFor(j).some((q) => q.key.indexOf("license_") === 0));
  const anyPreferredQ = jobs.filter((j) => api.questionsFor(j).some((q) => q.key === "license_preferred"));
  const j167 = jobs.find((j) => j.source_job_id === "1676761");
  const ok = unclearJobs.length === 12 && withLicenseQ.length === 12 && acceptedJobs.length === 22 &&
    acceptedWithLicenseQ.length === 0 && anyPreferredQ.length === 0 &&
    api.questionsFor(j167).every((q) => q.key.indexOf("license_") === 0 ? false : true);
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
  const ok = bad.length === 0 && parsed === 23 && notStated === 15 && parsed + notStated === 38 &&
    jobs.filter((j) => j.residence_parse_status === "ambiguous").length === 0;
  add("R32", "structured_residence_fields_valid_on_real_snapshot", ok, `parsed=${parsed} not_stated=${notStated} bad=${bad.slice(0, 4).join(",")}`);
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

const passed = results.filter((r) => r.pass).length;
console.log(JSON.stringify({ suite: "M2 remote RN jobs data/filter JS harness", total: results.length, passed, failed: results.length - passed, all_passed: passed === results.length, nlcActiveStates: nlcActive.length, cases: results }, null, 1));
process.exit(passed === results.length ? 0 : 1);
