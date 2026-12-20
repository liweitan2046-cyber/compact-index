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
  // 8. non-https / javascript: apply link is not rendered
  {
    const x = job({ apply_url: "javascript:alert(1)", canonical_url: "http://insecure.example/x" });
    const { ids } = loadPage(async () => ({ status: 200, ok: true, json: async () => payload([x]) }));
    await sleep(60);
    const card = ids["jobs-list"].children[0];
    let anchors = [];
    (function walk(n) { if (n.tagName === "A") anchors.push(n); (n.children || []).forEach(walk); })(card || makeEl("div"));
    add("J08", "unsafe_link_protocol_not_rendered", ids["jobs-list"].children.length === 1 && anchors.length === 0,
      "anchors=" + anchors.map((a) => a.href).join(","));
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

  const passed = results.filter((r) => r.pass).length;
  console.log(JSON.stringify({ suite: "M5.1.1 frontend JS harness", total: results.length, passed, failed: results.length - passed, all_passed: passed === results.length, cases: results }, null, 1));
  process.exit(passed === results.length ? 0 : 1);
}

run().catch((e) => { console.error(e); process.exit(2); });
