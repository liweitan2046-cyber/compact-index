/* Node harness for the M2 P0 timeout/recovery fix (T01-T10).
 *
 * Exercises the shared fetch helper (site/static/jobs/jobs-validity.js) and
 * both clients (site/static/home-jobs.js and site/static/jobs/jobs.js) with a
 * fake DOM, a controllable clock, captured interval callbacks and fetch mocks
 * that hang, reject, or resolve late. No external dependencies.
 */
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ROOT = path.resolve(__dirname, "..");
const CORE_PATH = path.join(ROOT, "site", "static", "jobs", "jobs-validity.js");
const HOME_PATH = path.join(ROOT, "site", "static", "home-jobs.js");
const PAGE_PATH = path.join(ROOT, "site", "static", "jobs", "jobs.js");
const CORE_CODE = fs.readFileSync(CORE_PATH, "utf8");
const HOME_CODE = fs.readFileSync(HOME_PATH, "utf8");
const PAGE_CODE = fs.readFileSync(PAGE_PATH, "utf8");

function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }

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
    getAttribute(k) { return this.attrs[k] === undefined ? null : this.attrs[k]; },
  };
  return el;
}

function makeClock(startNow) {
  const RealDate = Date;
  const clock = { t: typeof startNow === "number" ? startNow : RealDate.now(), realStart: RealDate.now() };
  class FakeDate extends RealDate {
    constructor(...args) {
      if (args.length === 0) super(clock.t + (RealDate.now() - clock.realStart));
      else super(...args);
    }
    static now() { return clock.t + (RealDate.now() - clock.realStart); }
  }
  return {
    Date: FakeDate,
    setNow(t) { clock.t = t; clock.realStart = RealDate.now(); },
    advance(ms) { clock.t += ms; clock.realStart = RealDate.now(); },
  };
}

class FakeAbortController {
  constructor() { this.signal = { aborted: false, reason: null }; this.aborted = false; }
  abort() { this.aborted = true; this.signal.aborted = true; this.signal.reason = "aborted"; }
}

function loadHome(fetchImpl, opts) {
  opts = opts || {};
  const clock = makeClock(opts.startNow);
  const status = makeEl("div"); status.setAttribute("data-jobs-live-status", ""); status.setAttribute("data-state", "loading");
  const list = makeEl("div"); list.setAttribute("data-jobs-live-list", "");
  const attrs = Object.assign({
    "data-jobs-api": "/api/jobs/remote-rn",
    "data-jobs-ttl-hours": "48",
    "data-jobs-refresh-minutes": "5",
    "data-jobs-max-items": "3",
    "data-jobs-timeout-ms": "40",
  }, opts.attrs || {});
  const root = {
    getAttribute(k) { return attrs[k] === undefined ? null : attrs[k]; },
    querySelector(sel) { return sel === "[data-jobs-live-status]" ? status : (sel === "[data-jobs-live-list]" ? list : null); },
  };
  const listeners = { doc: {}, win: {} };
  const document = {
    visibilityState: "visible",
    querySelector: (sel) => (sel === "[data-jobs-live]" ? root : null),
    createElement: (tag) => makeEl(tag),
    addEventListener: (ev, fn) => { (listeners.doc[ev] = listeners.doc[ev] || []).push(fn); },
  };
  const intervals = [];
  const win = {
    addEventListener: (ev, fn) => { (listeners.win[ev] = listeners.win[ev] || []).push(fn); },
  };
  const sandbox = {
    window: win, document, fetch: fetchImpl,
    AbortController: opts.abortClass === null ? undefined : (opts.abortClass || FakeAbortController),
    setTimeout: (fn, ms) => setTimeout(fn, Math.min(ms, 60000)),
    clearTimeout: (t) => clearTimeout(t),
    setInterval: (fn, ms) => { intervals.push({ fn, ms }); return { unref() {} }; },
    clearInterval: () => {},
    Date: clock.Date, URL, console,
  };
  if (opts.abortClass === null) delete sandbox.AbortController;
  vm.createContext(sandbox);
  if (!opts.skipCore) vm.runInContext(CORE_CODE, sandbox, { filename: "jobs-validity.js" });
  vm.runInContext(HOME_CODE, sandbox, { filename: "home-jobs.js" });
  return {
    status, list, listeners, intervals, clock, sandbox,
    tickRefresh() { intervals.forEach((it) => it.fn()); },
  };
}

function loadPage(fetchImpl, opts) {
  opts = opts || {};
  const clock = makeClock(opts.startNow);
  const ids = { "jobs-state": makeEl("div"), "jobs-list": makeEl("section"), "jobs-meta": makeEl("div") };
  ids["jobs-state"].hidden = false;
  const listeners = { doc: {}, win: {} };
  const document = {
    visibilityState: "visible",
    getElementById: (id) => ids[id] || null,
    createElement: (tag) => makeEl(tag),
    addEventListener: (ev, fn) => { (listeners.doc[ev] = listeners.doc[ev] || []).push(fn); },
  };
  const intervals = [];
  const win = {
    JOBS_CONFIG: Object.assign({ ttlHours: 48, refreshMinutes: 5, timeoutMs: 40 }, opts.config || {}),
    location: { origin: "http://127.0.0.1:8788" },
    addEventListener: (ev, fn) => { (listeners.win[ev] = listeners.win[ev] || []).push(fn); },
  };
  const sandbox = {
    window: win, document, fetch: fetchImpl,
    AbortController: opts.abortClass === null ? undefined : (opts.abortClass || FakeAbortController),
    setTimeout: (fn, ms) => setTimeout(fn, Math.min(ms, 60000)),
    clearTimeout: (t) => clearTimeout(t),
    setInterval: (fn, ms) => { intervals.push({ fn, ms }); return { unref() {} }; },
    clearInterval: () => {},
    Date: clock.Date, URL, console,
  };
  if (opts.abortClass === null) delete sandbox.AbortController;
  vm.createContext(sandbox);
  if (!opts.skipCore) vm.runInContext(CORE_CODE, sandbox, { filename: "jobs-validity.js" });
  vm.runInContext(PAGE_CODE, sandbox, { filename: "jobs.js" });
  return {
    ids, listeners, intervals, clock, sandbox,
    tickRefresh() { intervals.forEach((it) => it.fn()); },
  };
}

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
    allowed_residence_states: "", work_timezone: "Central Time", shift_text: "not stated",
    weekend_rule: "unclear", required_experience: "2+ years", preferred_experience: "not stated",
    specialty: "NICU", travel: "not stated", salary_text: "USD 30/hr", posted_at: "2026-12-08",
    last_verified_at: lv, valid_until: vu,
  }, overrides || {});
}

function payload(jobs, extra) {
  return Object.assign({
    generated_at: new Date().toISOString(),
    valid_until: jobs.length ? jobs[0].valid_until : "",
    status: jobs.length ? "ok" : "empty", total: jobs.length, employer_count: jobs.length ? 1 : 0, jobs,
  }, extra || {});
}

function okRes(p) {
  return { status: 200, ok: true, json: async () => p };
}

function deferred() {
  let resolve, reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

async function run() {
  const results = [];
  const add = (id, name, pass, detail) => results.push({ id, name, pass: !!pass, detail: String(detail || "") });

  // T01 normal request renders valid jobs (both clients)
  {
    const home = loadHome(async () => okRes(payload([job()])));
    const page = loadPage(async () => okRes(payload([job()])));
    await sleep(80);
    const okHome = home.list.children.length === 1 && home.status.hidden === true;
    const okPage = page.ids["jobs-list"].children.length === 1 && page.ids["jobs-state"].hidden === true;
    add("T01", "normal_request_renders_valid_jobs_both_clients", okHome && okPage,
      "home=" + home.list.children.length + " page=" + page.ids["jobs-list"].children.length);
  }

  // T02 a fetch that never settles is actively aborted at the configured timeout (both clients)
  {
    let homeCtrl = null, pageCtrl = null;
    const home = loadHome((url, init) => { homeCtrl = init && init.signal; return new Promise(() => {}); });
    const page = loadPage((url, init) => { pageCtrl = init && init.signal; return new Promise(() => {}); });
    await sleep(140);
    const okHome = home.status.getAttribute("data-state") === "timeout" && /timed out/i.test(home.status.textContent);
    const okPage = page.ids["jobs-state"].getAttribute("data-state") === "timeout" && /timed out/i.test(page.ids["jobs-state"].textContent);
    add("T02", "hanging_request_aborted_at_timeout_both_clients", okHome && okPage && !!homeCtrl && homeCtrl.aborted === true && !!pageCtrl && pageCtrl.aborted === true,
      "homeState=" + home.status.getAttribute("data-state") + " pageState=" + page.ids["jobs-state"].getAttribute("data-state") +
      " homeSignal=" + (homeCtrl && homeCtrl.aborted) + " pageSignal=" + (pageCtrl && pageCtrl.aborted));
  }

  // T03 inflight is released after timeout: the next refresh cycle issues a new request
  {
    let n = 0;
    const home = loadHome(() => { n++; return n === 1 ? new Promise(() => {}) : Promise.resolve(okRes(payload([job()]))); });
    await sleep(140);
    const afterTimeout = home.status.getAttribute("data-state") === "timeout";
    home.clock.advance(5 * 60 * 1000 + 100);
    home.tickRefresh();
    await sleep(100);
    add("T03", "inflight_released_after_timeout_next_cycle_requests", afterTimeout && n === 2 && home.list.children.length === 1 && home.status.hidden === true,
      "afterTimeout=" + afterTimeout + " requests=" + n + " cards=" + home.list.children.length);
  }

  // T04 old jobs must not stay visible as verified after a timed-out refresh
  {
    const base = Date.now();
    let n = 0;
    const j = job({ last_verified_at: new Date(base - 3600 * 1000).toISOString(), valid_until: new Date(base + 3600 * 1000).toISOString() });
    const home = loadHome(() => { n++; return n === 1 ? Promise.resolve(okRes(payload([j]))) : new Promise(() => {}); }, { startNow: base });
    await sleep(90);
    const before = home.list.children.length;
    home.clock.advance(5 * 60 * 1000 + 100);
    home.tickRefresh();
    await sleep(160);
    add("T04", "timed_out_refresh_hides_previously_shown_jobs", before === 1 && home.list.children.length === 0 &&
      home.status.getAttribute("data-state") === "timeout" && /No cached or expired postings/.test(home.status.textContent),
      "before=" + before + " after=" + home.list.children.length + " state=" + home.status.getAttribute("data-state"));
  }

  // T05 the refresh cycle after a timeout recovers with a normal request
  {
    let n = 0;
    const home = loadHome(() => { n++; return n === 1 ? new Promise(() => {}) : Promise.resolve(okRes(payload([job()]))); });
    const page = loadPage(() => { n++; return n === 1 ? new Promise(() => {}) : Promise.resolve(okRes(payload([job()]))); });
    await sleep(140);
    home.clock.advance(5 * 60 * 1000 + 100); home.tickRefresh();
    page.clock.advance(5 * 60 * 1000 + 100); page.tickRefresh();
    await sleep(100);
    add("T05", "refresh_cycle_after_timeout_recovers", home.list.children.length === 1 && page.ids["jobs-list"].children.length === 1 &&
      home.status.hidden === true && page.ids["jobs-state"].hidden === true && n === 4,
      "home=" + home.list.children.length + " page=" + page.ids["jobs-list"].children.length + " requests=" + n);
  }

  // T06 network recovery: failure hides jobs; online event re-fetches and shows jobs again
  {
    let n = 0;
    const base = Date.now();
    const j = job({ last_verified_at: new Date(base - 3600 * 1000).toISOString(), valid_until: new Date(base + 3600 * 1000).toISOString() });
    const home = loadHome(() => { n++; return n === 1 ? Promise.reject(new Error("offline")) : Promise.resolve(okRes(payload([j]))); }, { startNow: base });
    await sleep(80);
    const failed = home.list.children.length === 0 && home.status.getAttribute("data-state") === "unavailable";
    home.clock.advance(9000);
    (home.listeners.win["online"] || []).forEach((fn) => fn());
    await sleep(90);
    const recovered = home.list.children.length === 1 && home.status.hidden === true && n === 2;
    add("T06", "network_recovery_reshows_valid_jobs", failed && recovered, "failed=" + failed + " recovered=" + recovered + " requests=" + n);
  }

  // T07 a late response from an older request must never override the newer verification result
  {
    const base = Date.now();
    const d1 = deferred();
    const d2 = deferred();
    let n = 0;
    const jobA = job({ source_job_id: "OLD-1", title: "Stale Late Role", last_verified_at: new Date(base - 3600 * 1000).toISOString(), valid_until: new Date(base + 3600 * 1000).toISOString() });
    const jobB = job({ source_job_id: "NEW-2", title: "Fresh Confirmed Role", last_verified_at: new Date(base - 3600 * 1000).toISOString(), valid_until: new Date(base + 3600 * 1000).toISOString() });
    const home = loadHome(() => { n++; return n === 1 ? d1.promise : d2.promise; }, { startNow: base });
    await sleep(140); // request 1 times out
    home.clock.advance(5 * 60 * 1000 + 100);
    home.tickRefresh(); // request 2
    d2.resolve(okRes(payload([jobB])));
    await sleep(60);
    const afterNew = home.list.children.map((c) => c.getAttribute("data-job-id"));
    d1.resolve(okRes(payload([jobA]))); // late arrival of timed-out request 1
    await sleep(80);
    const afterLate = home.list.children.map((c) => c.getAttribute("data-job-id"));
    const ok = JSON.stringify(afterNew) === JSON.stringify(["NEW-2"]) && JSON.stringify(afterLate) === JSON.stringify(["NEW-2"]) && home.status.hidden === true;
    add("T07", "late_response_cannot_override_newer_result", ok, "afterNew=" + JSON.stringify(afterNew) + " afterLate=" + JSON.stringify(afterLate));
  }

  // T07b same guard on the standalone jobs.js client
  {
    const base = Date.now();
    const d1 = deferred();
    const d2 = deferred();
    let n = 0;
    const jobA = job({ source_job_id: "OLD-1", title: "Stale Late Role", last_verified_at: new Date(base - 3600 * 1000).toISOString(), valid_until: new Date(base + 3600 * 1000).toISOString() });
    const jobB = job({ source_job_id: "NEW-2", title: "Fresh Confirmed Role", last_verified_at: new Date(base - 3600 * 1000).toISOString(), valid_until: new Date(base + 3600 * 1000).toISOString() });
    const page = loadPage(() => { n++; return n === 1 ? d1.promise : d2.promise; }, { startNow: base });
    await sleep(140);
    page.clock.advance(5 * 60 * 1000 + 100);
    page.tickRefresh();
    d2.resolve(okRes(payload([jobB])));
    await sleep(60);
    d1.resolve(okRes(payload([jobA])));
    await sleep(80);
    const ids = page.ids["jobs-list"].children.map((c) => c.getAttribute("data-job-id"));
    add("T07b", "late_response_cannot_override_newer_result_jobs_page", JSON.stringify(ids) === JSON.stringify(["NEW-2"]), "ids=" + JSON.stringify(ids));
  }

  // T08 both clients share the single timeout/validity mechanism in the core (no private fetch/timeout code)
  {
    const coreHasTimeout = /DEFAULT_TIMEOUT_MS\s*=\s*10000/.test(CORE_CODE) && /AbortController/.test(CORE_CODE) && /request_timeout/.test(CORE_CODE);
    const homeUsesCore = /core\.fetchPayload\([^)]*timeoutMs/.test(HOME_CODE) && !/\bfetch\s*\(/.test(HOME_CODE.replace(/typeof fetch[^;]+/g, ""));
    const pageUsesCore = /core\.fetchPayload\([^)]*TIMEOUT_MS/.test(PAGE_CODE) && !/\bfetch\s*\(/.test(PAGE_CODE.replace(/typeof fetch[^;]+/g, ""));
    const homeAttr = /data-jobs-timeout-ms/.test(HOME_CODE);
    const pageCfg = /JOBS_CONFIG\s*&&\s*window\.JOBS_CONFIG\.timeoutMs/.test(PAGE_CODE);
    add("T08", "home_and_jobs_page_share_core_timeout_and_validity", coreHasTimeout && homeUsesCore && pageUsesCore && homeAttr && pageCfg,
      JSON.stringify({ coreHasTimeout, homeUsesCore, pageUsesCore, homeAttr, pageCfg }));
  }

  // T09 missing shared core fails safe: no jobs, explicit unavailable state, no fetch issued
  {
    let homeFetched = 0, pageFetched = 0;
    const home = loadHome(async () => { homeFetched++; return okRes(payload([job()])); }, { skipCore: true });
    const page = loadPage(async () => { pageFetched++; return okRes(payload([job()])); }, { skipCore: true });
    await sleep(50);
    const okHome = home.list.children.length === 0 && home.status.getAttribute("data-state") === "unavailable";
    const okPage = page.ids["jobs-list"].children.length === 0 && page.ids["jobs-state"].getAttribute("data-state") === "unavailable" && /temporarily unavailable/i.test(page.ids["jobs-state"].textContent);
    add("T09", "missing_core_or_script_failure_shows_no_unconfirmed_jobs", okHome && okPage && homeFetched === 0 && pageFetched === 0,
      "homeCards=" + home.list.children.length + " pageCards=" + page.ids["jobs-list"].children.length + " fetches=" + homeFetched + "/" + pageFetched);
  }

  // T10 timeout also protects a response body that never finishes parsing; 404/500/invalid/timeout stay distinct
  {
    const clock = makeClock(Date.now());
    const sandbox = {
      AbortController: FakeAbortController,
      setTimeout: (fn, ms) => setTimeout(fn, Math.min(ms, 60000)),
      clearTimeout: (t) => clearTimeout(t),
      Promise, Date: clock.Date, console,
    };
    vm.createContext(sandbox);
    vm.runInContext(CORE_CODE, sandbox, { filename: "jobs-validity.js" });
    const core = sandbox.CompactJobsValidity;
    const kind = (p) => p.then(() => "resolved", (e) => e.kind);
    const bodyHang = await kind(core.fetchPayload("/api/x", async () => ({ status: 200, ok: true, json: () => new Promise(() => {}) }), { timeoutMs: 30 }));
    const hang = await kind(core.fetchPayload("/api/x", () => new Promise(() => {}), { timeoutMs: 30 }));
    const e404 = await kind(core.fetchPayload("/api/x", async () => ({ status: 404, ok: false, json: async () => ({}) }), { timeoutMs: 200 }));
    const e500 = await kind(core.fetchPayload("/api/x", async () => ({ status: 500, ok: false, json: async () => ({}) }), { timeoutMs: 200 }));
    const einv = await kind(core.fetchPayload("/api/x", async () => ({ status: 200, ok: true, json: async () => { throw new Error("bad"); } }), { timeoutMs: 200 }));
    const enet = await kind(core.fetchPayload("/api/x", async () => { throw new Error("down"); }, { timeoutMs: 200 }));
    const ok = bodyHang === "timeout" && hang === "timeout" && e404 === "not_found" && e500 === "http" && einv === "invalid" && enet === "network" && core.DEFAULT_TIMEOUT_MS === 10000;
    add("T10", "body_parse_timeout_and_distinct_error_kinds", ok,
      JSON.stringify({ bodyHang, hang, e404, e500, einv, enet, defaultMs: core.DEFAULT_TIMEOUT_MS }));
  }

  // T10b timeout state stays distinct from generic unavailable on both clients (500 vs timeout wording)
  {
    const home500 = loadHome(async () => ({ status: 500, ok: false, json: async () => ({}) }));
    const page500 = loadPage(async () => ({ status: 500, ok: false, json: async () => ({}) }));
    await sleep(70);
    const homeT = loadHome(() => new Promise(() => {}));
    const pageT = loadPage(() => new Promise(() => {}));
    await sleep(140);
    const ok = home500.status.getAttribute("data-state") === "unavailable" && page500.ids["jobs-state"].getAttribute("data-state") === "unavailable" &&
      homeT.status.getAttribute("data-state") === "timeout" && pageT.ids["jobs-state"].getAttribute("data-state") === "timeout" &&
      /temporarily unavailable/i.test(home500.status.textContent) && /timed out/i.test(pageT.ids["jobs-state"].textContent);
    add("T10b", "timeout_state_distinct_from_http_500_state", ok,
      [home500.status.getAttribute("data-state"), page500.ids["jobs-state"].getAttribute("data-state"), homeT.status.getAttribute("data-state"), pageT.ids["jobs-state"].getAttribute("data-state")].join(","));
  }

  // T10c works without AbortController (older browsers): timeout still settles and inflight releases
  {
    let n = 0;
    const home = loadHome(() => { n++; return n === 1 ? new Promise(() => {}) : Promise.resolve(okRes(payload([job()]))); }, { abortClass: null });
    await sleep(120);
    const timedOut = home.status.getAttribute("data-state") === "timeout";
    home.clock.advance(5 * 60 * 1000 + 100);
    home.tickRefresh();
    await sleep(90);
    add("T10c", "timeout_without_abort_controller_still_releases_and_recovers", timedOut && n === 2 && home.list.children.length === 1,
      "timedOut=" + timedOut + " requests=" + n + " cards=" + home.list.children.length);
  }

  const passed = results.filter((r) => r.pass).length;
  console.log(JSON.stringify({ suite: "M2 jobs request timeout JS harness", total: results.length, passed, failed: results.length - passed, all_passed: passed === results.length, cases: results }, null, 1));
  process.exit(passed === results.length ? 0 : 1);
}

run().catch((e) => { console.error(e); process.exit(2); });
