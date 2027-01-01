/* Node harness for site/static/jobs/jobs.js (M5.1 frontend degradation tests).
 * No external dependencies: a tiny fake DOM + fetch. Outputs JSON results. */
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ROOT = path.resolve(__dirname, "..", "..", "..");
const CORE_PATH = path.join(ROOT, "site", "static", "jobs", "jobs-validity.js");
const JS_PATH = path.join(ROOT, "site", "static", "jobs", "jobs.js");
const RN_PATH = path.join(ROOT, "site", "static", "jobs", "remote-rn.js");
const CORE_CODE = fs.readFileSync(CORE_PATH, "utf8");
const CODE = fs.readFileSync(JS_PATH, "utf8");
const RN = require(RN_PATH);

function makeEl(tag) {
  const el = {
    tagName: (tag || "div").toUpperCase(),
    children: [],
    attrs: {},
    hidden: false,
    className: "",
    href: "",
    rel: "",
    target: "",
    _text: "",
    set textContent(v) { this._text = String(v); if (v === "") this.children = []; },
    get textContent() { return this._text + this.children.map((c) => c.textContent).join(" "); },
    appendChild(c) { this.children.push(c); return c; },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return this.attrs[k]; },
  };
  return el;
}

function loadPage(fetchImpl, opts) {
  opts = opts || {};
  const RealDate = Date;
  const clock = {
    t: typeof opts.startNow === "number" ? opts.startNow : RealDate.now(),
    realStart: RealDate.now(),
  };
  class FakeDate extends RealDate {
    constructor(...args) {
      if (args.length === 0) super(clock.t + (RealDate.now() - clock.realStart));
      else super(...args);
    }
    static now() { return clock.t + (RealDate.now() - clock.realStart); }
  }
  const ids = {
    "jobs-state": makeEl("div"),
    "jobs-list": makeEl("section"),
    "jobs-meta": makeEl("div"),
  };
  ids["jobs-state"].hidden = false;
  const listeners = { doc: {}, win: {} };
  const document = {
    visibilityState: "visible",
    getElementById: (id) => ids[id] || null,
    createElement: (tag) => makeEl(tag),
    addEventListener: (ev, fn) => { (listeners.doc[ev] = listeners.doc[ev] || []).push(fn); },
  };
  const win = {
    JOBS_CONFIG: { ttlHours: 48, refreshMinutes: 5 },
    location: { origin: "http://127.0.0.1:8788" },
    addEventListener: (ev, fn) => { (listeners.win[ev] = listeners.win[ev] || []).push(fn); },
  };
  const timers = [];
  const sandbox = {
    window: win,
    document,
    fetch: fetchImpl,
    setTimeout: (fn, ms) => { const t = setTimeout(fn, Math.min(ms, 60000)); timers.push(t); return t; },
    clearTimeout: (t) => clearTimeout(t),
    setInterval: (fn, ms) => { const t = setInterval(fn, ms); if (t.unref) t.unref(); return t; },
    clearInterval: (t) => clearInterval(t),
    Date: FakeDate, URL, console,
  };
  vm.createContext(sandbox);
  vm.runInContext(CORE_CODE, sandbox, { filename: "jobs-validity.js" });
  vm.runInContext(CODE, sandbox, { filename: "jobs.js" });
  return { ids, listeners, win, setNow: (t) => { clock.t = t; clock.realStart = RealDate.now(); } };
}

function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }

function job(overrides) {
  const now = Date.now();
  const lv = new Date(now - 3600 * 1000).toISOString().replace(/\.\d+Z$/, "Z");
  const vu = new Date(now + 47 * 3600 * 1000).toISOString();
  return Object.assign({
    employer_id: "centene", employer_name: "Centene", source_job_id: "1676761",
    title: "Clinical Review Nurse", role_family: "utilization_review",
    canonical_url: "https://jobs.centene.com/us/en/jobs/1676761/x/",
    apply_url: "https://centene.wd5.myworkdayjobs.com/Centene_External/job/x_1676761/apply",
    remote_type: "fully_remote", compact_rule: "accepted", compact_preferred: false,
    license_evidence_short: "Requires an RN Compact License or Texas RN license.",
    specified_licenses: "RN Compact License OR Texas RN license", residence_rule: "not_stated",
    allowed_residence_states: "unknown", work_timezone: "Central Time", shift_text: "not stated",
    weekend_rule: "unclear", required_experience: "2+ years", preferred_experience: "not stated",
    specialty: "NICU", travel: "not stated", salary_text: "USD 30/hr", posted_at: "2026-12-08",
    last_verified_at: lv, valid_until: vu,
  }, overrides || {});
}

function payload(jobs, extra) {
  return Object.assign({
    generated_at: new Date().toISOString(), valid_until: jobs.length ? jobs[0].valid_until : "",
    status: jobs.length ? "ok" : "empty", total: jobs.length, employer_count: jobs.length ? 1 : 0, jobs,
  }, extra || {});
}

async function run() {
  const results = [];
  const add = (id, name, pass, detail) => results.push({ id, name, pass: !!pass, detail: String(detail || "") });

  // 1. normal
  {
    const { ids } = loadPage(async () => ({ status: 200, ok: true, json: async () => payload([job()]) }));
    await sleep(60);
    const cards = ids["jobs-list"].children.length;
    add("J01", "normal_payload_renders_verified_job", cards === 1 && ids["jobs-state"].hidden === true,
      "cards=" + cards + " stateHidden=" + ids["jobs-state"].hidden);
  }
  // 2. expired job in response is dropped
  {
    const old = job({ valid_until: new Date(Date.now() - 1000).toISOString() });
    const { ids } = loadPage(async () => ({ status: 200, ok: true, json: async () => payload([old]) }));
    await sleep(60);
    const cards = ids["jobs-list"].children.length;
    add("J02", "expired_job_in_payload_never_rendered", cards === 0 && ids["jobs-state"].getAttribute("data-state") === "empty",
      "cards=" + cards + " state=" + ids["jobs-state"].getAttribute("data-state"));
  }
  // 3. open page expiry removes job automatically (B06)
  {
    const soon = job({ valid_until: new Date(Date.now() + 250).toISOString() });
    const { ids } = loadPage(async () => ({ status: 200, ok: true, json: async () => payload([soon]) }));
    await sleep(60);
    const before = ids["jobs-list"].children.length;
    await sleep(450);
    const after = ids["jobs-list"].children.length;
    add("J03", "expiry_while_page_open_removes_job", before === 1 && after === 0 &&
      ids["jobs-state"].getAttribute("data-state") === "empty",
      "before=" + before + " after=" + after + " state=" + ids["jobs-state"].getAttribute("data-state"));
  }
  // 4. 404 distinct state
  {
    const { ids } = loadPage(async () => ({ status: 404, ok: false, json: async () => ({}) }));
    await sleep(60);
    const txt = ids["jobs-state"].textContent;
    add("J04", "http_404_distinct_unavailable_state", ids["jobs-list"].children.length === 0 &&
      ids["jobs-state"].getAttribute("data-state") === "unavailable" && /404/.test(txt), txt);
  }
  // 5. 500/network distinct error
  {
    const { ids } = loadPage(async () => { throw new Error("network down"); });
    await sleep(60);
    const txt = ids["jobs-state"].textContent;
    add("J05", "network_error_hides_jobs_and_keeps_checker", ids["jobs-list"].children.length === 0 &&
      ids["jobs-state"].getAttribute("data-state") === "unavailable" &&
      /temporarily unavailable/i.test(txt) && /checker/i.test(txt), txt);
  }
  // 6. explicit empty state distinct from error
  {
    const { ids } = loadPage(async () => ({ status: 200, ok: true, json: async () => payload([], { status: "empty" }) }));
    await sleep(60);
    add("J06", "empty_state_distinct_from_error", ids["jobs-list"].children.length === 0 &&
      ids["jobs-state"].getAttribute("data-state") === "empty" &&
      /No verified openings/i.test(ids["jobs-state"].textContent), ids["jobs-state"].textContent);
  }
  // 7. job missing valid_until is dropped
  {
    const bad = job(); delete bad.valid_until;
    const { ids } = loadPage(async () => ({ status: 200, ok: true, json: async () => payload([bad]) }));
    await sleep(60);
    add("J07", "job_without_valid_until_is_dropped", ids["jobs-list"].children.length === 0,
      "cards=" + ids["jobs-list"].children.length);
  }
  // 8. non-https / javascript: job with unsafe links is rejected; safe sibling renders https-only links
  {
    const bad = job({ apply_url: "javascript:alert(1)", canonical_url: "http://insecure.example/x" });
    const good = job();
    const { ids } = loadPage(async () => ({ status: 200, ok: true, json: async () => payload([bad, good]) }));
    await sleep(60);
    const card = ids["jobs-list"].children[0];
    let anchors = [];
    (function walk(n) { if (n.tagName === "A") anchors.push(n); (n.children || []).forEach(walk); })(card || makeEl("div"));
    add("J08", "unsafe_link_protocol_job_rejected_and_safe_links_only",
      ids["jobs-list"].children.length === 1 && anchors.length >= 1 && anchors.every((a) => /^https:\/\//.test(a.href)),
      "cards=" + ids["jobs-list"].children.length + " anchors=" + anchors.map((a) => a.href).join(","));
  }
  // 9. pageshow persisted revalidates and removes expired cached job
  {
    let n = 0;
    const soon = job({ valid_until: new Date(Date.now() + 200).toISOString() });
    const { ids, listeners, win } = loadPage(async () => {
      n++;
      return { status: 200, ok: true, json: async () => payload(n === 1 ? [soon] : []) };
    });
    await sleep(50);
    const before = ids["jobs-list"].children.length;
    await sleep(300);
    (listeners.win["pageshow"] || []).forEach((fn) => fn({ persisted: true }));
    await sleep(80);
    const after = ids["jobs-list"].children.length;
    add("J09", "pageshow_bfcache_revalidates_validity", before === 1 && after === 0,
      "before=" + before + " after=" + after + " fetches=" + n);
  }
  // 10. no stale storage APIs used; 5-minute refresh configured
  {
    const usesStorage = /localStorage|sessionStorage/.test(CODE);
    const hasInterval = /setInterval\(/.test(CODE) && /REFRESH_MS/.test(CODE);
    add("J10", "no_browser_storage_and_periodic_refresh", !usesStorage && hasInterval,
      "storage=" + usesStorage + " interval=" + hasInterval);
  }
  // 11. remaining 1s: rendered then removed at exact expiry
  {
    const soon = job({ valid_until: new Date(Date.now() + 1000).toISOString() });
    const { ids } = loadPage(async () => ({ status: 200, ok: true, json: async () => payload([soon]) }));
    await sleep(60);
    const before = ids["jobs-list"].children.length;
    await sleep(1150);
    const after = ids["jobs-list"].children.length;
    add("J11", "remaining_1s_renders_then_removed_at_expiry",
      before === 1 && after === 0 && ids["jobs-state"].getAttribute("data-state") === "empty",
      "before=" + before + " after=" + after + " state=" + ids["jobs-state"].getAttribute("data-state"));
  }
  // 12. remaining 10s / 29s stay visible (cache window never crosses deadline)
  {
    const base = Date.now();
    const j10 = job({ source_job_id: "10s", valid_until: new Date(base + 10000).toISOString() });
    const j29 = job({ source_job_id: "29s", valid_until: new Date(base + 29000).toISOString() });
    const { ids } = loadPage(async () => ({ status: 200, ok: true, json: async () => payload([j10, j29]) }));
    await sleep(120);
    const c1 = ids["jobs-list"].children.length;
    await sleep(300);
    const c2 = ids["jobs-list"].children.length;
    add("J12", "remaining_10s_and_29s_stay_visible", c1 === 2 && c2 === 2, "c1=" + c1 + " c2=" + c2);
  }
  // 13. TTL boundary (last_verified_at + 48h) removes job even if valid_until is far
  {
    const base = Date.now();
    const lv = new Date(base - 48 * 3600 * 1000 + 700).toISOString();
    const j = job({ last_verified_at: lv, valid_until: new Date(base + 3600 * 1000).toISOString() });
    const { ids } = loadPage(async () => ({ status: 200, ok: true, json: async () => payload([j]) }));
    await sleep(60);
    const before = ids["jobs-list"].children.length;
    await sleep(950);
    const after = ids["jobs-list"].children.length;
    add("J13", "ttl_boundary_removes_job_even_if_valid_until_far", before === 1 && after === 0,
      "before=" + before + " after=" + after);
  }
  // 14. fetch must bypass browser/CDN cache (cache: no-store) on same-origin API
  {
    let seen = null;
    const { ids } = loadPage(async (url, options) => {
      seen = { url, options };
      return { status: 200, ok: true, json: async () => payload([job()]) };
    });
    await sleep(60);
    const ok = !!seen && seen.url === "/api/jobs/remote-rn" && !!seen.options && seen.options.cache === "no-store";
    add("J14", "fetch_uses_same_origin_api_with_no_store", ok && ids["jobs-list"].children.length === 1,
      JSON.stringify(seen && { url: seen.url, cache: seen.options && seen.options.cache }));
  }
  // 15. focus revalidation after refresh interval fetches and removes closed job
  {
    const base = Date.now();
    const j = job({ last_verified_at: new Date(base - 3600 * 1000).toISOString(),
      valid_until: new Date(base + 3600 * 1000).toISOString() });
    let n = 0;
    const { ids, listeners, setNow } = loadPage(async () => {
      n++;
      return { status: 200, ok: true, json: async () => payload(n === 1 ? [j] : []) };
    }, { startNow: base });
    await sleep(60);
    const before = ids["jobs-list"].children.length;
    setNow(base + 9000);
    (listeners.win["focus"] || []).forEach((fn) => fn());
    await sleep(100);
    const after = ids["jobs-list"].children.length;
    add("J15", "focus_after_interval_refetches_and_removes_closed",
      before === 1 && after === 0 && n === 2 && ids["jobs-state"].getAttribute("data-state") === "empty",
      "before=" + before + " after=" + after + " fetches=" + n);
  }
  // 16. bfcache/history restore after interval refetches and removes closed job
  {
    const base = Date.now();
    const j = job({ last_verified_at: new Date(base - 3600 * 1000).toISOString(),
      valid_until: new Date(base + 3600 * 1000).toISOString() });
    let n = 0;
    const { ids, listeners, setNow } = loadPage(async () => {
      n++;
      return { status: 200, ok: true, json: async () => payload(n === 1 ? [j] : []) };
    }, { startNow: base });
    await sleep(60);
    const before = ids["jobs-list"].children.length;
    setNow(base + 9000);
    (listeners.win["pageshow"] || []).forEach((fn) => fn({ persisted: true }));
    await sleep(100);
    const after = ids["jobs-list"].children.length;
    add("J16", "pageshow_history_restore_after_interval_removes_closed",
      before === 1 && after === 0 && n === 2,
      "before=" + before + " after=" + after + " fetches=" + n);
  }
  // 17. online refresh picks up a new payload version
  {
    const base = Date.now();
    const jobA = job({ source_job_id: "A1", valid_until: new Date(base + 3600 * 1000).toISOString() });
    const jobB = job({ source_job_id: "B2", valid_until: new Date(base + 3600 * 1000).toISOString() });
    let n = 0;
    const { ids, listeners } = loadPage(async () => {
      n++;
      return { status: 200, ok: true, json: async () => payload(n === 1 ? [jobA] : [jobB]) };
    }, { startNow: base });
    await sleep(60);
    const first = ids["jobs-list"].children.length === 1 &&
      ids["jobs-list"].children[0].getAttribute("data-job-id") === "A1";
    (listeners.win["online"] || []).forEach((fn) => fn());
    await sleep(100);
    const second = ids["jobs-list"].children.length === 1 &&
      ids["jobs-list"].children[0].getAttribute("data-job-id") === "B2";
    add("J17", "online_refresh_takes_new_payload_version", first && second && n === 2,
      "first=" + first + " second=" + second + " fetches=" + n);
  }

  // ---- M5.3 micro-patch: restricted_time_zones residence wording & filters ----
  const rnJob = (id, overrides) => Object.assign({
    employer_id: "devoted", employer_name: "Devoted Health", source_job_id: id,
    title: "Transitions of Care RN Case Manager", role_family: "case_management",
    compact_rule: "required", compact_preferred: false, compact_conflict: false,
    residence_rule: "not_stated", residence_scope: "not_stated", residence_parse_status: "not_stated",
    allowed_residence_state_codes: [], excluded_residence_state_codes: [],
    residence_restrictions_text: "", residence_evidence: "",
    work_timezone: "Central Time", weekend_rule: "not_stated",
    required_experience: "not stated", specialty: "Case management",
    last_verified_at: new Date().toISOString(), posted_at: "2026-12-10"
  }, overrides || {});
  const rnRestricted = (id, overrides) => rnJob(id, Object.assign({
    residence_rule: "restricted_time_zones", residence_scope: "unknown", residence_parse_status: "ambiguous",
    residence_evidence: "Must reside in Central, Mountain, or Pacific time zones."
  }, overrides || {}));
  const RN_EXPECTED_TZ = "Restricted by time zone \u2014 confirm with employer";

  // J18 (a): residenceKey returns restricted_time_zones and label is nurse-readable
  {
    const rj = rnRestricted("R3831");
    const key = RN.residenceKey(rj);
    const label = RN.RESIDENCE_LABELS.restricted_time_zones;
    const plainKey = RN.residenceKey(rnJob("P1"));
    const ok = key === "restricted_time_zones" && label === "Restricted by time zone" && plainKey === "not_stated";
    add("J18", "restricted_time_zone_residence_key_and_label", ok,
      `key=${key} label=${label} plainKey=${plainKey}`);
  }
  // J19 (b): summary/text/short never say Not stated; explicit time-zone wording
  {
    const rj = rnRestricted("R3832");
    const rjNotStatedStatus = rnRestricted("R3832b", { residence_scope: "not_stated", residence_parse_status: "not_stated" });
    const a = RN.residenceText(rj), b = RN.residenceShort(rj), c = RN.residenceText(rjNotStatedStatus);
    const good = (s) => s !== "Not stated" && /time zone/i.test(s) && /confirm with employer/i.test(s) && s === RN_EXPECTED_TZ;
    const ok = good(a) && good(b) && good(c);
    add("J19", "restricted_time_zone_summary_is_explicit_not_not_stated", ok,
      `text=${JSON.stringify(a)} short=${JSON.stringify(b)} notStatedStatus=${JSON.stringify(c)}`);
  }
  // J20 (c): stateMatches stays fail-closed for restricted_time_zones; parsed rules still match
  {
    const rj = rnRestricted("R3831");
    const cfg = { nlcActiveStates: ["TX", "CA", "CO", "WA"], states: [] };
    const matched = ["CA", "TX", "CO", "WA"].filter((c) => RN.stateMatches(rj, c, cfg));
    const matchedAll = RN.ALL_STATE_CODES.filter((c) => RN.stateMatches(rj, c, cfg));
    const parsed = rnJob("PARSED", { residence_rule: "required_in_state", residence_scope: "listed_states", residence_parse_status: "parsed", allowed_residence_state_codes: ["TX"] });
    const parsedOK = RN.stateMatches(parsed, "TX", cfg) === true && RN.stateMatches(parsed, "CA", cfg) === false;
    const mode = RN.allowedStatesFor(rj, cfg).mode;
    const ok = matched.length === 0 && matchedAll.length === 0 && mode === "unknown" && parsedOK;
    add("J20", "restricted_time_zone_never_matches_any_state_filter", ok,
      `matched=${matched.join(",")} all=${matchedAll.length} mode=${mode} parsed=${parsedOK}`);
  }
  // J21 (d): filter options split restricted_time_zones vs not_stated; filter selects only the 2
  {
    const list = [
      rnRestricted("R3831"), rnRestricted("R3832"),
      rnJob("N1"), rnJob("N2"), rnJob("N3"),
      rnJob("C1", { residence_rule: "required_in_state", residence_scope: "listed_states", residence_parse_status: "parsed", allowed_residence_state_codes: ["CA"] })
    ];
    const cfg = { nlcActiveStates: ["CA", "TX"], states: [] };
    const opts = RN.buildFilterOptions(list);
    const counts = {};
    const order = [];
    opts.residence.forEach((o) => { counts[o.value] = o.count; order.push(o.value); });
    const sTz = RN.defaultState(); sTz.residence = ["restricted_time_zones"];
    const tzJobs = RN.filterJobs(list, sTz, cfg).map((j) => j.source_job_id);
    const sNs = RN.defaultState(); sNs.residence = ["not_stated"];
    const nsJobs = RN.filterJobs(list, sNs, cfg).map((j) => j.source_job_id);
    const sState = RN.defaultState(); sState.state = "CA";
    const caJobs = RN.filterJobs(list, sState, cfg).map((j) => j.source_job_id);
    const ok = counts.restricted_time_zones === 2 && counts.not_stated === 3 &&
      order.indexOf("restricted_time_zones") !== -1 && order.indexOf("not_stated") !== -1 &&
      order.indexOf("restricted_time_zones") < order.indexOf("not_stated") &&
      tzJobs.length === 2 && tzJobs.join(",") === "R3831,R3832" &&
      nsJobs.length === 3 && nsJobs.indexOf("R3831") === -1 && nsJobs.indexOf("R3832") === -1 &&
      caJobs.length === 1 && caJobs[0] === "C1";
    add("J21", "residence_filter_options_split_time_zone_and_not_stated", ok,
      `counts=${JSON.stringify(counts)} order=${order.join(",")} tzJobs=${tzJobs.join(",")} ns=${nsJobs.length} ca=${caJobs.join(",")}`);
  }
  // J22 (e): plain not_stated unchanged; restricted question is natural
  {
    const plain = rnJob("PLAIN");
    const plainOK = RN.residenceKey(plain) === "not_stated" && RN.residenceText(plain) === "Not stated" && RN.residenceShort(plain) === "Not stated";
    const qs = RN.questionsFor(rnRestricted("R3831"));
    const tzQ = qs.find((q) => q.key === "residence_time_zone");
    const genericQ = qs.find((q) => q.key === "residence");
    const natural = !!tzQ && /time zones?/i.test(tzQ.text) && /Central, Mountain or Pacific/.test(tzQ.text) && !genericQ &&
      !/residence_rule|residence_parse_status|restricted_time_zones|not_stated/.test(tzQ.text);
    const ok = plainOK && natural;
    add("J22", "plain_not_stated_unchanged_and_restricted_question_natural", ok,
      `plain=${RN.residenceText(plain)} tzQ=${tzQ ? tzQ.text : "missing"}`);
  }

  // ---- V2-A01 P1-01: experience parsing, buckets, required vs preferred ----
  const expJob = (id, req, pref, extra) => rnJob(id, Object.assign({
    required_experience: req, preferred_experience: pref === undefined ? "not stated" : pref
  }, extra || {}));

  // J23: real counterexamples R81739 and R81484 move from not_stated to y2_4
  {
    const r81739 = expJob("R81739",
      "Active unrestricted RN license in a US state or territory; two (2) years direct clinical experience as an RN required",
      "Compact licensure preferred; BSN preferred; certification in case management, pharmacy, rehabilitation nursing or related specialty highly preferred");
    const r81484 = expJob("R81484",
      "Active unrestricted RN compact licensure; two (2) years of recent clinical practice experience",
      "Bachelor's degree in nursing (BSN) preferred");
    const s = RN.defaultState(); s.exp = ["y2_4"];
    const ids = RN.filterJobs([r81739, r81484, expJob("OTHER", "5+ years of RN experience")], s, {}).map((j) => j.source_job_id);
    const ok = RN.experienceBucket(r81739) === "y2_4" && RN.experienceBucket(r81484) === "y2_4" &&
      RN.EXPERIENCE_LABELS.y2_4 === "2\u20134 years" &&
      ids.indexOf("R81739") !== -1 && ids.indexOf("R81484") !== -1 && ids.indexOf("OTHER") === -1;
    add("J23", "experience_real_counterexamples_classified_y2_4_and_filtered", ok,
      `R81739=${RN.experienceBucket(r81739)} R81484=${RN.experienceBucket(r81484)} filtered=${ids.join(",")}`);
  }
  // J24: units, words, parenthetical digits, ranges, months and 5+
  {
    const cases = [
      ["one (1) year of RN experience", "le1", 1],
      ["two years of RN experience", "y2_4", 2],
      ["two (2) years of recent clinical practice experience", "y2_4", 2],
      ["three (3) years of clinical experience", "y2_4", 3],
      ["five (5) years of nursing experience", "y5plus", 5],
      ["3-4 years RN care management experience", "y2_4", 3],
      ["3\u20134 years of related experience", "y2_4", 3],
      ["3 to 4 years of clinical experience", "y2_4", 3],
      ["5+ years of clinical experience", "y5plus", 5],
      ["18 months of RN experience", "y2_4", 1.5],
      ["6 months of clinical experience", "le1", 0.5],
      ["24 months of clinical experience", "y2_4", 2],
      ["60 months of clinical experience", "y5plus", 5],
      ["minimum 2 years of clinical experience", "y2_4", 2],
      ["4+ years of clinical experience", "y2_4", 4]
    ];
    const bad = [];
    cases.forEach(([txt, bucket, years]) => {
      const j = expJob("E", txt);
      if (RN.experienceBucket(j) !== bucket) bad.push(txt + " => " + RN.experienceBucket(j) + " (want " + bucket + ")");
      const my = RN.minYears(txt);
      if (my !== years) bad.push(txt + " minYears=" + my + " (want " + years + ")");
    });
    add("J24", "experience_units_words_ranges_months_parsed", bad.length === 0, bad.join(" | ") || "all " + cases.length + " cases OK");
  }
  // J25: required wins over preferred; empty / no-year text stays not_stated
  {
    const req1Pref3 = expJob("RP", "1 year of RN experience required", "3 years of RN experience preferred");
    const noYears = expJob("NOYEARS", "Current unrestricted RN license in a US state or territory; case management, rehabilitation nursing or related specialty certification highly preferred; BSN preferred", "5 years of experience preferred");
    const empty = expJob("EMPTY", "", "5 years of RN experience");
    const stated = expJob("NS", "not stated", "5 years of RN experience");
    const ok = RN.experienceBucket(req1Pref3) === "le1" &&
      RN.experienceBucket(noYears) === "not_stated" &&
      RN.experienceBucket(empty) === "not_stated" &&
      RN.experienceBucket(stated) === "not_stated" &&
      RN.experienceLabel(empty) === "Not stated";
    add("J25", "experience_required_not_overridden_by_preferred_and_empty_not_stated", ok,
      `req1Pref3=${RN.experienceBucket(req1Pref3)} noYears=${RN.experienceBucket(noYears)} empty=${RN.experienceBucket(empty)} stated=${RN.experienceBucket(stated)}`);
  }
  // J26: complex OR alternatives, nested specialty, structured fields and see_requirements
  {
    const orJob = expJob("OR", "2 years of acute care RN experience or 4 years of case management experience");
    const orJob2 = expJob("OR2", "3 years in any combination of clinical, case/utilization management and/or disease condition management experience, or provider operations and/or health insurance experience");
    const nested = expJob("NEST", "5 years of RN experience, including 2 years of ICU experience");
    const degreeOr = expJob("DEG", "Graduate of an Accredited School of Nursing or Bachelor's degree and 2\u20134 years of related experience");
    const equiv = expJob("EQ", "BA/BS in a health-related field and minimum of 5 years of clinical experience, or equivalent combination of education and experience");
    const structured = expJob("ST", "2 years of RN experience", "", { experience_min_years: 5, experience_parse_status: "parsed" });
    const structuredSee = expJob("STSEE", "2 years of RN experience", "", { experience_parse_status: "see_requirements" });
    const structuredNone = expJob("STNONE", "2 years of RN experience", "", { experience_parse_status: "not_stated" });
    const list = [orJob, orJob2, nested, degreeOr, equiv, structured, structuredSee, structuredNone, expJob("PLAIN", "2 years of RN experience")];
    const opts = RN.buildFilterOptions(list).exp;
    const seeOpt = opts.find((o) => o.value === "see_requirements");
    const s = RN.defaultState(); s.exp = ["see_requirements"];
    const seeIds = RN.filterJobs(list, s, {}).map((j) => j.source_job_id);
    const ok = RN.EXPERIENCE_LABELS.see_requirements === "See employer requirements" &&
      RN.experienceBucket(orJob) === "see_requirements" && RN.experienceBucket(orJob2) === "see_requirements" &&
      RN.experienceBucket(nested) === "see_requirements" &&
      RN.experienceBucket(degreeOr) === "y2_4" && RN.experienceBucket(equiv) === "y5plus" &&
      RN.experienceBucket(structured) === "y5plus" &&
      RN.experienceBucket(structuredSee) === "see_requirements" &&
      RN.experienceBucket(structuredNone) === "not_stated" &&
      !!seeOpt && seeOpt.count === 4 && seeOpt.label === "See employer requirements" &&
      seeIds.join(",") === "OR,OR2,NEST,STSEE";
    add("J26", "experience_complex_or_nested_structured_see_requirements", ok,
      `OR=${RN.experienceBucket(orJob)} OR2=${RN.experienceBucket(orJob2)} NEST=${RN.experienceBucket(nested)} DEG=${RN.experienceBucket(degreeOr)} EQ=${RN.experienceBucket(equiv)} ST=${RN.experienceBucket(structured)} STSEE=${RN.experienceBucket(structuredSee)} STNONE=${RN.experienceBucket(structuredNone)} opt=${JSON.stringify(seeOpt)} seeIds=${seeIds.join(",")}`);
  }

  // ---- V2-A01 P1-02: residence time zone vs shift time zone ----
  const r3832 = rnRestricted("R3832", {
    work_timezone: "CT/MT/PT time zones; Monday-Friday 10am-6:30pm or 10:30am-7pm ET",
    shift_text: "Monday-Friday 10am-6:30pm ET or 10:30am-7:00pm ET; candidates must be located in CT/MT/PT time zones; bilingual English/Spanish required",
    required_experience: "Unrestricted Compact RN license; 3-4 years RN care management/telephonic case management experience; fully bilingual English/Spanish"
  });
  const r3831 = rnRestricted("R3831", {
    work_timezone: "CT/MT/PT time zones; Monday-Friday 8:30-5:00 MST/PST",
    shift_text: "Monday-Friday 8:30-5:00 MST/PST; candidates must be located in CT/MT/PT time zones",
    required_experience: "Unrestricted Compact RN license; 3-4 years RN care management/telephonic case management experience"
  });

  // J27: R3832 shift ET -> eastern (not other, not 4 work zones); residence CT/MT/PT kept separate
  {
    const info = RN.timezoneInfo(r3832);
    const sE = RN.defaultState(); sE.tz = ["eastern"];
    const sC = RN.defaultState(); sC.tz = ["central"];
    const sM = RN.defaultState(); sM.tz = ["mountain"];
    const sP = RN.defaultState(); sP.tz = ["pacific"];
    const sMul = RN.defaultState(); sMul.tz = ["multiple"];
    const ok = RN.timezoneBucket(r3832) === "eastern" &&
      RN.timezoneBucket(r3832.work_timezone) === "eastern" &&
      info.bucket === "eastern" && info.buckets.join(",") === "eastern" &&
      info.residenceText === "CT/MT/PT" && info.shiftText === "ET" &&
      info.evidence === r3832.work_timezone &&
      RN.filterJobs([r3832], sE, {}).length === 1 &&
      RN.filterJobs([r3832], sC, {}).length === 0 &&
      RN.filterJobs([r3832], sM, {}).length === 0 &&
      RN.filterJobs([r3832], sP, {}).length === 0 &&
      RN.filterJobs([r3832], sMul, {}).length === 0;
    add("J27", "timezone_R3832_shift_ET_residence_CT_MT_PT_split", ok,
      `bucket=${RN.timezoneBucket(r3832)} info=${JSON.stringify({ b: info.bucket, buckets: info.buckets, res: info.residenceText, shift: info.shiftText })}`);
  }
  // J28: R3831 shift MST/PST matches Mountain, Pacific and Multiple; residence stays CT/MT/PT
  {
    const info = RN.timezoneInfo(r3831);
    const hit = (v) => { const s = RN.defaultState(); s.tz = [v]; return RN.filterJobs([r3831], s, {}).length === 1; };
    const ok = RN.timezoneBucket(r3831) === "multiple" &&
      info.buckets.slice().sort().join(",") === "mountain,pacific" &&
      info.residenceText === "CT/MT/PT" && info.shiftText === "MST/PST" &&
      hit("mountain") && hit("pacific") && hit("multiple") &&
      !hit("eastern") && !hit("central");
    add("J28", "timezone_R3831_shift_MST_PST_matches_mountain_pacific_multiple", ok,
      `bucket=${RN.timezoneBucket(r3831)} buckets=${info.buckets.join(",")} res=${info.residenceText} shift=${info.shiftText} m=${hit("mountain")} p=${hit("pacific")} mul=${hit("multiple")} e=${hit("eastern")}`);
  }
  // J29: single/multi zones, daylight abbreviations, Connecticut ambiguity, residence-only, unknown
  {
    const cases = [
      ["Central Time", "central"],
      ["EST", "eastern"],
      ["EDT", "eastern"],
      ["PST", "pacific"],
      ["PDT", "pacific"],
      ["MST", "mountain"],
      ["CST/EST", "multiple"],
      ["Eastern or Central Time", "multiple"],
      ["MST and PST preferred", "multiple"],
      ["Local hours", "other"],
      ["not stated", "not_stated"],
      ["unknown", "not_stated"],
      ["", "not_stated"]
    ];
    const bad = [];
    cases.forEach(([raw, want]) => {
      const got = RN.timezoneBucket(raw);
      if (got !== want) bad.push(JSON.stringify(raw) + " => " + got + " (want " + want + ")");
    });
    const ct = RN.timezoneInfo("Connecticut (CT)");
    if (ct.bucket === "central" || ct.buckets.indexOf("central") !== -1 || ct.buckets.indexOf("eastern") !== -1) bad.push("Connecticut (CT) misread: " + JSON.stringify(ct));
    const ctShift = RN.timezoneInfo("Remote in Connecticut (CT); Monday-Friday 9am-5pm ET");
    if (ctShift.bucket !== "eastern" || ctShift.buckets.indexOf("central") !== -1) bad.push("Connecticut with ET shift: " + ctShift.bucket + "/" + ctShift.buckets.join(","));
    const ctResidents = RN.timezoneInfo("CT residents only; Monday-Friday 9-5 ET");
    if (ctResidents.bucket !== "eastern" || ctResidents.buckets.indexOf("central") !== -1) bad.push("CT residents with ET shift: " + ctResidents.bucket + "/" + ctResidents.buckets.join(","));
    const resOnly = RN.timezoneInfo("Candidates must live in CT/MT/PT time zones");
    if (resOnly.bucket !== "not_stated" || resOnly.buckets.length !== 0 || resOnly.residenceText !== "CT/MT/PT" || resOnly.shiftText !== "") {
      bad.push("residence-only: " + JSON.stringify({ b: resOnly.bucket, buckets: resOnly.buckets, res: resOnly.residenceText, shift: resOnly.shiftText }));
    }
    add("J29", "timezone_context_sensitive_single_multi_daylight_connecticut_residence_only", bad.length === 0, bad.join(" | ") || "all cases OK");
  }
  // J30: P1-02 fail-closed state match, residence wording unchanged, questions consistent, filters
  {
    const cfg = { nlcActiveStates: ["CA", "TX", "CO", "WA"], states: [] };
    const statesBlocked = ["CA", "TX", "CO", "WA"].every((c) => RN.stateMatches(r3831, c, cfg) === false && RN.stateMatches(r3832, c, cfg) === false);
    const sCA = RN.defaultState(); sCA.state = "CA";
    const caJobs = RN.filterJobs([r3831, r3832], sCA, cfg);
    const q32 = RN.questionsFor(r3832).find((q) => q.key === "residence_time_zone");
    const q31 = RN.questionsFor(r3831).find((q) => q.key === "residence_time_zone");
    const qOk = !!q32 && !!q31 && /CT/.test(q32.text) && /MT/.test(q32.text) && /PT/.test(q32.text) && /\bET\b/.test(q32.text) &&
      /MST\/PST/.test(q31.text) && !/residence_rule|residence_parse_status|restricted_time_zones|work_timezone|shift_timezone/.test(q32.text + " " + q31.text);
    const resUnchanged = RN.residenceShort(r3831) === RN_EXPECTED_TZ && RN.residenceShort(r3832) === RN_EXPECTED_TZ;
    const opts = RN.buildFilterOptions([r3831, r3832]);
    const tzCounts = {}; opts.tz.forEach((o) => { tzCounts[o.value] = o.count; });
    const expCounts = {}; opts.exp.forEach((o) => { expCounts[o.value] = o.count; });
    const ok = statesBlocked && caJobs.length === 0 && qOk && resUnchanged &&
      tzCounts.eastern === 1 && tzCounts.multiple === 1 && tzCounts.mountain === 1 && tzCounts.pacific === 1 && tzCounts.central === undefined &&
      expCounts.y2_4 === 2;
    add("J30", "timezone_state_fail_closed_questions_filters_consistent", ok,
      `statesBlocked=${statesBlocked} ca=${caJobs.length} res=${resUnchanged} q32=${q32 ? q32.text : "missing"} q31=${q31 ? q31.text : "missing"} tz=${JSON.stringify(tzCounts)}`);
  }

  // ---- V2-A02 P1-04: free-text search q never in URL; storage degradation ----
  // J31: toQuery omits q entirely; controlled filters still serialize
  {
    const s1 = RN.defaultState(); s1.q = "Devoted_Privacy_Test_999";
    const s2 = RN.defaultState(); s2.q = "Devoted_Privacy_Test_999"; s2.license = ["required"]; s2.state = "TX"; s2.sort = "verified";
    const ok = RN.toQuery(s1) === "" &&
      RN.toQuery(s2) === "?license=required&state=TX&sort=verified" &&
      RN.toQuery(s2).indexOf("Devoted_Privacy_Test_999") === -1 &&
      RN.toQuery(s2).indexOf("q=") === -1;
    add("J31", "toQuery_never_serializes_q_keeps_controlled_filters", ok, `s1=${RN.toQuery(s1)} s2=${RN.toQuery(s2)}`);
  }
  // J32: legacy ?q= links parse once, then stripQParam removes only q and keeps other params
  {
    const legacy = "?q=Legacy_Query_888&license=required";
    const parsed = RN.parseQuery(legacy);
    const stripped = RN.stripQParam(legacy);
    const ok = parsed.q === "Legacy_Query_888" && parsed.license.join(",") === "required" &&
      RN.hasQParam(legacy) === true && stripped === "?license=required" && RN.hasQParam(stripped) === false &&
      RN.stripQParam("?q=only") === "" && RN.stripQParam("?license=required&q=x&sort=posted") === "?license=required&sort=posted" &&
      RN.stripQParam("?licence=keep&q=Secret_999") === "?licence=keep" &&
      RN.stripQParam("?%71=Encoded_777&state=TX") === "?state=TX" &&
      RN.toQuery(parsed) === "?license=required";
    add("J32", "legacy_q_parsed_once_and_stripped_from_url", ok,
      `stripped=${stripped} has=${RN.hasQParam(legacy)} remains=${RN.hasQParam(stripped)}`);
  }
  // J33: stored view carries q for same-tab restore without putting it in search
  {
    const now = 1790000000000;
    const raw = RN.buildStoredView("?license=required", 120, now, [], "Devoted_Privacy_Test_999");
    const v = RN.sanitizeStoredView(raw, "?license=required", now + 1000);
    const noQ = RN.sanitizeStoredView(RN.buildStoredView("?license=required", 0, now, []), "?license=required", now + 1000);
    const mismatch = RN.sanitizeStoredView(raw, "?license=posted", now + 1000);
    const longQ = RN.buildStoredView("", 0, now, [], "x".repeat(200));
    const trimmed = RN.sanitizeStoredView(longQ, "", now + 1000);
    const ok = !!v && v.q === "Devoted_Privacy_Test_999" && v.scrollY === 120 &&
      !!noQ && noQ.q === "" && mismatch === null && !!trimmed && trimmed.q.length === 80 &&
      JSON.parse(raw).search === "?license=required" && JSON.parse(raw).search.indexOf("q=") === -1;
    add("J33", "stored_view_keeps_q_only_in_session_view_not_url", ok,
      `q=${v ? v.q : "null"} noQ=${noQ ? JSON.stringify(noQ.q) : "null"} mismatch=${mismatch === null} trimmed=${trimmed ? trimmed.q.length : -1}`);
  }
  // J34: storage failures degrade silently; Clear all resets q in state and stored view
  {
    const throwing = {
      getItem() { throw new Error("SecurityError: storage disabled"); },
      setItem() { throw new Error("SecurityError: storage disabled"); }
    };
    const mem = (() => {
      const m = {};
      return { getItem: (k) => (k in m ? m[k] : null), setItem: (k, v) => { m[k] = String(v); } };
    })();
    const now = 1790000000000;
    let wrote = null;
    try {
      const okWrite = RN.storeView(throwing, RN.buildStoredView("", 0, now, [], "Secret_999"));
      const badRead = RN.loadStoredView(throwing, "", now);
      const stored = RN.buildStoredView("", 0, now, [], "Secret_999");
      RN.storeView(mem, stored);
      const restored = RN.loadStoredView(mem, "", now + 10);
      // Clear all: state resets (q included) and the stored copy is rewritten with q=""
      const s = RN.parseQuery("?q=Legacy_Query_888&license=required");
      const cleared = RN.defaultState();
      RN.storeView(mem, RN.buildStoredView("", 0, now, [], cleared.q));
      const afterClear = RN.loadStoredView(mem, "", now + 10);
      const ok = okWrite === false && badRead === null && !!restored && restored.q === "Secret_999" &&
        cleared.q === "" && RN.toQuery(cleared) === "" && !!afterClear && afterClear.q === "" &&
        s.q === "Legacy_Query_888";
      add("J34", "sessionStorage_failure_degrades_and_clear_all_clears_q", ok,
        `okWrite=${okWrite} badRead=${badRead === null} restored=${restored ? restored.q : "null"} afterClear=${afterClear ? JSON.stringify(afterClear.q) : "null"}`);
    } catch (e) {
      add("J34", "sessionStorage_failure_degrades_and_clear_all_clears_q", false, "threw: " + e.message);
    }
  }

  // ---- V2-B01: date precision, quick filters, <=3 compare, storage compat ----
  // J35: UTC minute precision for timestamped ISO, day fallback, safe invalid fallback
  {
    const stamp = RN.formatTimestampUtc("2026-12-21T01:48:53Z");
    const dayOnly = RN.formatTimestampUtc("2026-12-18");
    const bad = RN.formatTimestampUtc("not-a-date");
    const empty = RN.formatTimestampUtc("");
    const prec = [RN.formatDatePrecision("2026-12-21T01:48:53Z"), RN.formatDatePrecision("2026-12-18"), RN.formatDatePrecision("not-a-date"), RN.formatDatePrecision("")];
    const dayUnchanged = RN.formatDay("2026-12-21T01:48:53Z") === "December 21, 2026";
    const ok = stamp === "Dec 21, 2026 \u00b7 01:48 UTC" && dayOnly === "Dec 18, 2026" &&
      bad === "Not stated" && empty === "Not stated" &&
      prec.join(",") === "minute,day,none,none" && dayUnchanged;
    add("J35", "date_precision_utc_minute_day_fallback_and_formatDay_unchanged", ok,
      `stamp=${stamp} day=${dayOnly} bad=${bad} prec=${prec.join(",")} formatDay=${dayUnchanged}`);
  }
  // J36: quick filters only offer options that exist in current supply
  {
    const opts = RN.buildFilterOptions([job()]);
    const specs = RN.quickFilterSpec(opts).map((s) => s.group + ":" + s.value);
    const cfgMini = { nlcActiveStates: ["CA", "TX"], states: [{ code: "CA", name: "California" }, { code: "TX", name: "Texas" }] };
    const jTx = job({
      employer_id: "tx1", source_job_id: "T1", residence_rule: "required_in_state",
      residence_scope: "listed_states", residence_parse_status: "parsed",
      residence_allowed_codes: ["TX"], residence_excluded_codes: []
    });
    const states = RN.quickStateOptions([jTx], cfgMini, cfgMini.states).map((s) => s.value);
    const emptySpec = RN.quickFilterSpec(RN.buildFilterOptions([]));
    const ok = specs.indexOf("license:accepted") !== -1 && specs.indexOf("role:utilization_review") !== -1 &&
      specs.indexOf("weekend:no_weekends") === -1 && specs.indexOf("role:telephone_triage") === -1 &&
      states.join(",") === "TX" && emptySpec.length === 0;
    add("J36", "quick_filters_only_render_values_present_in_supply", ok, `specs=${specs.join("|")} states=${states.join(",")}`);
  }
  // J37: compare cap of 3 with exact notice, stale removal, and toggle off
  {
    const valid = [
      job({ employer_id: "a", source_job_id: "1" }), job({ employer_id: "b", source_job_id: "2" }),
      job({ employer_id: "c", source_job_id: "3" }), job({ employer_id: "d", source_job_id: "4" })
    ];
    const ids = valid.map((j) => RN.domIdFor(j));
    let cur = [];
    for (let i = 0; i < 3; i++) { const r = RN.toggleCompareId(cur, ids[i], valid); cur = r.compare; }
    const fourth = RN.toggleCompareId(cur, ids[3], valid);
    const dirty = RN.cleanCompareIds([ids[0], "rn-detail-missing-9", ids[0], ids[1], ids[2], ids[3], "bad id"], valid);
    const removed = RN.toggleCompareId(cur, ids[1], valid);
    const expired = RN.cleanCompareIds([ids[0], ids[2], "rn-detail-expired-0"], [valid[0], valid[2]]);
    const ok = cur.length === 3 && fourth.full === true && fourth.compare.length === 3 &&
      fourth.notice === "Compare up to 3 roles. Remove one to add another." &&
      dirty.join(",") === [ids[0], ids[1], ids[2]].join(",") &&
      removed.compare.join(",") === [ids[0], ids[2]].join(",") && removed.notice === "" &&
      expired.join(",") === [ids[0], ids[2]].join(",");
    add("J37", "compare_cap_three_notice_and_stale_job_removal", ok,
      `cur=${cur.length} fourth=${fourth.full}/${fourth.notice} dirty=${dirty.length} removed=${removed.compare.length}`);
  }
  // J38: compare list persists inside compact-rn-jobs-view with backward compatibility
  {
    const now = 1790000000000;
    const oldRaw = RN.buildStoredView("?license=required", 40, now, [], "q1"); // 5-arg legacy call
    const oldParsed = JSON.parse(oldRaw);
    const oldV = RN.sanitizeStoredView(oldRaw, "?license=required", now + 1000);
    const raw = RN.buildStoredView("", 0, now, [], "", ["rn-detail-a-1", "bad id", "rn-detail-a-1", "rn-detail-b-2", "rn-detail-c-3", "rn-detail-d-4"]);
    const parsed = JSON.parse(raw);
    const v = RN.sanitizeStoredView(raw, "", now + 1000);
    const legacyNoField = RN.sanitizeStoredView(JSON.stringify({ search: "", scrollY: 0, at: now, expanded: [], q: "" }), "", now + 1000);
    const s = RN.defaultState(); s.license = ["required"]; s.q = "hidden search";
    const q = RN.toQuery(s);
    const ok = oldParsed.compare.join(",") === "" && oldV.compare.length === 0 &&
      parsed.compare.length === 3 && parsed.compare[0] === "rn-detail-a-1" && v.compare.length === 3 &&
      legacyNoField && legacyNoField.compare.length === 0 && q === "?license=required" && q.indexOf("compare") === -1;
    add("J38", "stored_view_compare_roundtrip_and_legacy_compat", ok,
      `legacy=${oldParsed.compare.length} parsed=${parsed.compare.length} v=${v.compare.join(",")} q=${q}`);
  }
  // J39: compare summary rows cover every required field with preferred flag kept separate
  {
    const cfg = { nlcActiveStates: ["CA", "TX"], states: [] };
    const j = job({
      posted_at: "2026-12-18", last_verified_at: "2026-12-21T01:48:53Z",
      compact_rule: "accepted", compact_preferred: true, salary_text: "USD 45/hr",
      residence_rule: "restricted_states", residence_scope: "listed_states", residence_parse_status: "parsed",
      residence_allowed_codes: ["TX", "CA"], residence_excluded_codes: ["NY"],
      weekend_rule: "no_weekends"
    });
    const rows = RN.compareSummary(j, cfg);
    const keys = rows.map((r) => r.key);
    const by = {}; rows.forEach((r) => { by[r.key] = r; });
    const want = ["employer", "role", "license", "residency", "schedule", "weekend", "experience", "pay", "dates"];
    const ok = keys.join(",") === want.join(",") &&
      /Job ID/.test(by.employer.value) && by.role.value === "Utilization review" &&
      by.license.value === "Compact license accepted" && /Compact preferred \(not required\)/.test(by.license.extra) &&
      /Allowed:/.test(by.residency.extra || "") && /Excluded: NY/.test(by.residency.extra || "") &&
      by.weekend.value.length > 0 &&
      by.experience.value.indexOf("2") !== -1 && by.pay.value === "USD 45/hr" &&
      by.dates.value === "Posted Dec 18, 2026 \u00b7 Last verified Dec 21, 2026 \u00b7 01:48 UTC" &&
      by.dates.value.indexOf("00:00") === -1;
    add("J39", "compare_summary_fields_dates_and_preferred_note", ok, JSON.stringify(by.dates) + " keys=" + keys.join(","));
  }

  // ---- Sprint 2B: role-lock prefilter + hidden duplicate Role filter ----
  // J40: valid role locks are recognized; invalid/empty values are ignored
  {
    const vals = RN.ROLE_LOCKS.slice().sort().join(",");
    const ok = vals === "case_management,telephone_triage,utilization_review" &&
      RN.normalizeRoleLock("utilization_review") === "utilization_review" &&
      RN.normalizeRoleLock("telephone_triage") === "telephone_triage" &&
      RN.normalizeRoleLock("case_management") === "case_management" &&
      RN.normalizeRoleLock("bogus") === "" && RN.normalizeRoleLock("") === "" &&
      RN.normalizeRoleLock(null) === "";
    add("J40", "role_lock_valid_values_normalized", ok,
      `locks=${vals} bad=${JSON.stringify(RN.normalizeRoleLock("bogus"))}`);
  }
  // J41: filterByRoleLock keeps only the locked role_family (others untouched)
  {
    const list = [
      rnJob("U1", { employer_id: "a", role_family: "utilization_review" }),
      rnJob("C1", { employer_id: "b", role_family: "case_management" }),
      rnJob("T1", { employer_id: "c", role_family: "telephone_triage" }),
      rnJob("U2", { employer_id: "d", role_family: "utilization_review" })
    ];
    const u = RN.filterByRoleLock(list, "utilization_review").map((j) => j.source_job_id);
    const t = RN.filterByRoleLock(list, "telephone_triage").map((j) => j.source_job_id);
    const all = RN.filterByRoleLock(list, "").map((j) => j.source_job_id);
    const ok = u.join(",") === "U1,U2" && t.join(",") === "T1" &&
      all.join(",") === "U1,C1,T1,U2" && list.length === 4;
    add("J41", "role_lock_prefilters_valid_jobs_by_role_family", ok,
      `u=${u.join(",")} t=${t.join(",")} all=${all.join(",")}`);
  }
  // J42: browser boot reads data-jobs-role-lock and hides the duplicate Role filter
  {
    const src = fs.readFileSync(RN_PATH, "utf8");
    const ok = src.indexOf('getAttribute("data-jobs-role-lock")') !== -1 &&
      src.indexOf("filterByRoleLock(jobs, roleLock)") !== -1 &&
      src.indexOf("roleLock ? null : fieldset(\"role\"") !== -1 &&
      src.indexOf('sp.group !== "role"') !== -1 &&
      src.indexOf("ssrCardsPresent") !== -1 &&
      src.indexOf('[data-ssr="1"]') !== -1;
    add("J42", "role_lock_boot_and_ssr_hydration_wiring", ok,
      `roleAttr=${src.indexOf('getAttribute("data-jobs-role-lock")') !== -1} hiddenRole=${src.indexOf('sp.group !== "role"') !== -1}`);
  }

  // J43: Wave 2 #08 — stored view is scoped to pathname: same path restores
  // q/expanded/scrollY/compare (including returning from a detail page), while
  // another list path never inherits the old search.
  {
    const now = 1790000000000;
    const listPath = "/jobs/remote-rn/";
    const triagePath = "/jobs/remote-rn/triage/";
    const raw = RN.buildStoredView("", 300, now, ["rn-detail-a--1"], "Humana", ["rn-detail-a--1", "rn-detail-b--2"], listPath);
    const parsed = JSON.parse(raw);
    const samePath = RN.sanitizeStoredView(raw, "", now + 1000, listPath);
    const sameNoSlash = RN.sanitizeStoredView(raw, "", now + 1000, "/jobs/remote-rn");
    const crossPath = RN.sanitizeStoredView(raw, "", now + 1000, triagePath);
    const crossNoSlash = RN.sanitizeStoredView(raw, "", now + 1000, "/jobs/remote-rn/triage");
    const mem = (() => {
      const m = {};
      return { getItem: (k) => (k in m ? m[k] : null), setItem: (k, v) => { m[k] = String(v); } };
    })();
    const wroteList = RN.storeView(mem, raw, listPath);
    const restoredBack = RN.loadStoredView(mem, "", now + 1000, listPath);
    const restoredTriage = RN.loadStoredView(mem, "", now + 1000, triagePath);
    const legacyRaw = RN.buildStoredView("?license=required", 40, now, [], "q1");
    const wroteLegacy = RN.storeView(mem, legacyRaw);
    const legacyLoad = RN.loadStoredView(mem, "?license=required", now + 1000);
    const ok = wroteList === true && parsed.path === listPath &&
      !!samePath && samePath.q === "Humana" && samePath.scrollY === 300 &&
      samePath.expanded.join(",") === "rn-detail-a--1" && samePath.compare.length === 2 &&
      !!sameNoSlash && sameNoSlash.q === "Humana" &&
      crossPath === null && crossNoSlash === null &&
      !!restoredBack && restoredBack.q === "Humana" && restoredTriage === null &&
      RN.viewKeyFor(listPath) !== RN.viewKeyFor(triagePath) &&
      wroteLegacy === true && !!legacyLoad && legacyLoad.q === "q1";
    add("J43", "stored_view_scoped_by_pathname_same_path_restore_cross_path_isolated", ok,
      `path=${parsed.path} same=${samePath ? samePath.q : "null"} cross=${crossPath === null} triage=${restoredTriage === null} keys=${RN.viewKeyFor(listPath)}|${RN.viewKeyFor(triagePath)}`);
  }

  const passed = results.filter((r) => r.pass).length;
  console.log(JSON.stringify({ suite: "M5.1.1 frontend JS harness", total: results.length, passed, failed: results.length - passed, all_passed: passed === results.length, cases: results }, null, 1));
  process.exit(passed === results.length ? 0 : 1);
}

run().catch((e) => { console.error(e); process.exit(2); });
