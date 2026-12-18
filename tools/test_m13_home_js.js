/* Node harness for the M1.3 homepage live jobs block (site/static/home-jobs.js)
 * plus the shared validity core (site/static/jobs/jobs-validity.js).
 * No external dependencies: tiny fake DOM + fetch. Outputs JSON results. */
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ROOT = path.resolve(__dirname, "..");
const CORE_PATH = path.join(ROOT, "site", "static", "jobs", "jobs-validity.js");
const HOME_PATH = path.join(ROOT, "site", "static", "home-jobs.js");
const CORE_CODE = fs.readFileSync(CORE_PATH, "utf8");
const HOME_CODE = fs.readFileSync(HOME_PATH, "utf8");

function makeEl(tag) {
  const el = {
    tagName: (tag || "div").toUpperCase(),
    children: [],
    attrs: {},
    hidden: false,
    className: "",
    _text: "",
    set textContent(v) { this._text = String(v); if (v === "") this.children = []; },
    get textContent() { return this._text + this.children.map((c) => c.textContent).join(" "); },
    appendChild(c) { this.children.push(c); return c; },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return this.attrs[k]; },
  };
  return el;
}

function makeRoot(opts) {
  opts = opts || {};
  const status = makeEl("div");
  status.setAttribute("data-jobs-live-status", "");
  status.setAttribute("data-state", "loading");
  const list = makeEl("div");
  list.setAttribute("data-jobs-live-list", "");
  const attrs = Object.assign({
    "data-jobs-api": "/api/jobs/remote-rn",
    "data-jobs-ttl-hours": "48",
    "data-jobs-refresh-minutes": "5",
    "data-jobs-max-items": "3",
  }, opts.attrs || {});
  const root = {
    tagName: "DIV",
    attrs,
    getAttribute(k) { return attrs[k] === undefined ? null : attrs[k]; },
    querySelector(sel) {
      if (sel === "[data-jobs-live-status]") return status;
      if (sel === "[data-jobs-live-list]") return list;
      return null;
    },
  };
  return { root, status, list };
}

function loadLive(fetchImpl, opts) {
  opts = opts || {};
  const RealDate = Date;
  const clock = { t: typeof opts.startNow === "number" ? opts.startNow : RealDate.now(), realStart: RealDate.now() };
  class FakeDate extends RealDate {
    constructor(...args) {
      if (args.length === 0) super(clock.t + (RealDate.now() - clock.realStart));
      else super(...args);
    }
    static now() { return clock.t + (RealDate.now() - clock.realStart); }
  }
  const { root, status, list } = makeRoot(opts);
  const listeners = { doc: {}, win: {} };
  const document = {
    visibilityState: "visible",
    querySelector: (sel) => (sel === "[data-jobs-live]" ? root : null),
    createElement: (tag) => makeEl(tag),
    addEventListener: (ev, fn) => { (listeners.doc[ev] = listeners.doc[ev] || []).push(fn); },
  };
  const win = {
    addEventListener: (ev, fn) => { (listeners.win[ev] = listeners.win[ev] || []).push(fn); },
  };
  const sandbox = {
    window: win,
    document,
    fetch: fetchImpl,
    setTimeout: (fn, ms) => { const t = setTimeout(fn, Math.min(ms, 60000)); return t; },
    clearTimeout: (t) => clearTimeout(t),
    setInterval: (fn, ms) => { const t = setInterval(fn, ms); if (t.unref) t.unref(); return t; },
    clearInterval: (t) => clearInterval(t),
    Date: FakeDate, URL, console,
  };
  vm.createContext(sandbox);
  if (!opts.skipCore) vm.runInContext(CORE_CODE, sandbox, { filename: "jobs-validity.js" });
  vm.runInContext(HOME_CODE, sandbox, { filename: "home-jobs.js" });
  return {
    root, status, list, listeners, win,
    setNow: (t) => { clock.t = t; clock.realStart = RealDate.now(); },
  };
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

function okRes(p) {
  return { status: 200, ok: true, json: async () => p };
}

function cardTitles(list) {
  return list.children.map((card) => {
    const all = [];
    (function walk(n) { if (n && n.tagName) all.push(n); ((n && n.children) || []).forEach(walk); })(card);
    const h3 = all.find((c) => c.tagName === "H3");
    return h3 ? h3.textContent : "";
  });
}

async function run() {
  const results = [];
  const add = (id, name, pass, detail) => results.push({ id, name, pass: !!pass, detail: String(detail || "") });

  // H01 normal payload: max 3, distinct employers, sorted by last_verified desc, no stale/expired/hybrid
  {
    const now = Date.now();
    const jobs = [
      job({ employer_id: "acme", employer_name: "Acme", source_job_id: "A-2", title: "Acme Later", last_verified_at: new Date(now - 1000).toISOString(), valid_until: new Date(now + 47 * 3600 * 1000).toISOString() }),
      job({ employer_id: "zeta", employer_name: "Zeta", source_job_id: "Z-1", title: "Zeta First", last_verified_at: new Date(now - 500).toISOString(), valid_until: new Date(now + 47 * 3600 * 1000).toISOString() }),
      job({ employer_id: "acme", employer_name: "Acme", source_job_id: "A-1", title: "Acme Earlier", last_verified_at: new Date(now - 2000).toISOString(), valid_until: new Date(now + 47 * 3600 * 1000).toISOString() }),
      job({ employer_id: "beta", employer_name: "Beta", source_job_id: "B-1", title: "Beta Second", last_verified_at: new Date(now - 1500).toISOString(), valid_until: new Date(now + 47 * 3600 * 1000).toISOString() }),
      job({ employer_id: "gamma", employer_name: "Gamma", source_job_id: "G-1", title: "Gamma Third", last_verified_at: new Date(now - 3000).toISOString(), valid_until: new Date(now + 47 * 3600 * 1000).toISOString() }),
      job({ employer_id: "stale", employer_name: "Stale", source_job_id: "S-1", title: "Stale TTL", last_verified_at: new Date(now - 49 * 3600 * 1000).toISOString(), valid_until: new Date(now + 47 * 3600 * 1000).toISOString() }),
      job({ employer_id: "expired", employer_name: "Expired", source_job_id: "E-1", title: "Expired Deadline", last_verified_at: new Date(now - 1000).toISOString(), valid_until: new Date(now - 1000).toISOString() }),
      job({ employer_id: "hybrid", employer_name: "Hybrid", source_job_id: "H-1", title: "Hybrid Role", remote_type: "hybrid", last_verified_at: new Date(now - 100).toISOString(), valid_until: new Date(now + 47 * 3600 * 1000).toISOString() }),
    ];
    const { status, list } = loadLive(async () => okRes(payload(jobs)));
    await sleep(60);
    const titles = cardTitles(list);
    const ok = list.children.length === 3 && titles[0] === "Zeta First" && titles[1] === "Acme Later" && titles[2] === "Beta Second" && status.hidden === true;
    add("H01", "normal_payload_renders_max3_distinct_sorted", ok, "titles=" + JSON.stringify(titles) + " statusHidden=" + status.hidden);
  }
  // H02 expiry while page open removes job and shows empty state
  {
    const soon = job({ valid_until: new Date(Date.now() + 250).toISOString() });
    const { status, list } = loadLive(async () => okRes(payload([soon])));
    await sleep(60);
    const before = list.children.length;
    await sleep(450);
    const after = list.children.length;
    add("H02", "expiry_while_page_open_removes_job", before === 1 && after === 0 && status.getAttribute("data-state") === "empty" && /No verified remote RN roles/.test(status.textContent),
      "before=" + before + " after=" + after + " state=" + status.getAttribute("data-state"));
  }
  // H03 TTL boundary (last_verified_at + 48h) removes job even if valid_until is far
  {
    const base = Date.now();
    const lv = new Date(base - 48 * 3600 * 1000 + 700).toISOString();
    const j = job({ last_verified_at: lv, valid_until: new Date(base + 3600 * 1000).toISOString() });
    const { status, list } = loadLive(async () => okRes(payload([j])));
    await sleep(60);
    const before = list.children.length;
    await sleep(950);
    const after = list.children.length;
    add("H03", "ttl_boundary_removes_job_even_if_valid_until_far", before === 1 && after === 0 && status.getAttribute("data-state") === "empty",
      "before=" + before + " after=" + after);
  }
  // H04 network failure hides jobs, keeps checker message
  {
    const { status, list } = loadLive(async () => { throw new Error("network down"); });
    await sleep(60);
    const txt = status.textContent;
    add("H04", "network_error_hides_jobs_and_keeps_checker_available", list.children.length === 0 &&
      status.getAttribute("data-state") === "unavailable" && /temporarily unavailable/i.test(txt) && /checker above is unaffected/i.test(txt) &&
      status.className.indexOf("is-error") !== -1, txt);
  }
  // H05 HTTP 500 / invalid JSON / unexpected shape all fail safe
  {
    const r1 = loadLive(async () => ({ status: 500, ok: false, json: async () => ({}) }));
    await sleep(50);
    const r2 = loadLive(async () => ({ status: 200, ok: true, json: async () => { throw new Error("bad json"); } }));
    await sleep(50);
    const r3 = loadLive(async () => okRes({ status: "ok", jobs: "not-an-array" }));
    await sleep(50);
    const ok = [r1, r2, r3].every((r) => r.list.children.length === 0 && r.status.getAttribute("data-state") === "unavailable");
    add("H05", "http_error_invalid_json_and_bad_shape_fail_safe", ok,
      [r1, r2, r3].map((r) => r.status.getAttribute("data-state") + ":" + r.list.children.length).join(","));
  }
  // H06 404 distinct message
  {
    const { status, list } = loadLive(async () => ({ status: 404, ok: false, json: async () => ({}) }));
    await sleep(60);
    add("H06", "http_404_distinct_unavailable_message", list.children.length === 0 &&
      status.getAttribute("data-state") === "unavailable" && /not available in this build/i.test(status.textContent), status.textContent);
  }
  // H07 explicit empty state distinct from error
  {
    const { status, list } = loadLive(async () => okRes(payload([], { status: "empty" })));
    await sleep(60);
    add("H07", "empty_state_distinct_from_error", list.children.length === 0 &&
      status.getAttribute("data-state") === "empty" && /No verified remote RN roles right now/i.test(status.textContent) &&
      status.className.indexOf("is-error") === -1, status.textContent);
  }
  // H08 degraded payload with no jobs hides all listings and shows unavailable
  {
    const { status, list } = loadLive(async () => okRes(payload([], { status: "degraded" })));
    await sleep(60);
    add("H08", "degraded_payload_without_jobs_shows_unavailable", list.children.length === 0 && status.getAttribute("data-state") === "unavailable", status.textContent);
  }
  // H09 pageshow(bfcache) revalidates and removes a job closed on the server
  {
    const base = Date.now();
    const j = job({ last_verified_at: new Date(base - 3600 * 1000).toISOString(), valid_until: new Date(base + 3600 * 1000).toISOString() });
    let n = 0;
    const { status, list, listeners, setNow } = loadLive(async () => {
      n++;
      return okRes(payload(n === 1 ? [j] : []));
    }, { startNow: base });
    await sleep(60);
    const before = list.children.length;
    setNow(base + 9000);
    (listeners.win["pageshow"] || []).forEach((fn) => fn({ persisted: true }));
    await sleep(100);
    add("H09", "pageshow_history_restore_refetches_and_removes_closed", before === 1 && list.children.length === 0 && n === 2 &&
      status.getAttribute("data-state") === "empty", "before=" + before + " after=" + list.children.length + " fetches=" + n);
  }
  // H10 focus revalidation after interval
  {
    const base = Date.now();
    const j = job({ last_verified_at: new Date(base - 3600 * 1000).toISOString(), valid_until: new Date(base + 3600 * 1000).toISOString() });
    let n = 0;
    const { list, listeners, setNow } = loadLive(async () => {
      n++;
      return okRes(payload(n === 1 ? [j] : []));
    }, { startNow: base });
    await sleep(60);
    const before = list.children.length;
    setNow(base + 9000);
    (listeners.win["focus"] || []).forEach((fn) => fn());
    await sleep(100);
    add("H10", "focus_after_interval_refetches_and_removes_closed", before === 1 && list.children.length === 0 && n === 2,
      "before=" + before + " after=" + list.children.length + " fetches=" + n);
  }
  // H11 online refresh takes new payload version
  {
    const base = Date.now();
    const a = job({ source_job_id: "A1", title: "Role A", valid_until: new Date(base + 3600 * 1000).toISOString() });
    const b = job({ source_job_id: "B2", title: "Role B", valid_until: new Date(base + 3600 * 1000).toISOString() });
    let n = 0;
    const { list, listeners } = loadLive(async () => {
      n++;
      return okRes(payload(n === 1 ? [a] : [b]));
    }, { startNow: base });
    await sleep(60);
    const first = cardTitles(list)[0] === "Role A";
    (listeners.win["online"] || []).forEach((fn) => fn());
    await sleep(100);
    const second = cardTitles(list)[0] === "Role B";
    add("H11", "online_refresh_takes_new_payload_version", first && second && n === 2, "first=" + first + " second=" + second + " fetches=" + n);
  }
  // H12 fetch uses same-origin API with no-store and omit credentials
  {
    let seen = null;
    const { list } = loadLive(async (url, options) => {
      seen = { url, options };
      return okRes(payload([job()]));
    });
    await sleep(60);
    const ok = !!seen && seen.url === "/api/jobs/remote-rn" && seen.options && seen.options.cache === "no-store" && seen.options.credentials === "omit" && list.children.length === 1;
    add("H12", "fetch_uses_same_origin_api_no_store_omit_credentials", ok, JSON.stringify(seen && { url: seen.url, cache: seen.options.cache, credentials: seen.options.credentials }));
  }
  // H13 no browser storage APIs and periodic refresh configured
  {
    const usesStorage = /localStorage|sessionStorage/.test(HOME_CODE + CORE_CODE);
    const hasInterval = /setInterval\(/.test(HOME_CODE) && /refreshMs/.test(HOME_CODE);
    add("H13", "no_browser_storage_and_periodic_refresh", !usesStorage && hasInterval, "storage=" + usesStorage + " interval=" + hasInterval);
  }
  // H14 missing shared core fails safe (no jobs, unavailable message)
  {
    const { status, list } = loadLive(async () => okRes(payload([job()])), { skipCore: true });
    await sleep(30);
    add("H14", "missing_validity_core_fails_safe", list.children.length === 0 && status.getAttribute("data-state") === "unavailable" && /temporarily unavailable/i.test(status.textContent), status.textContent);
  }
  // H15 job missing valid_until / required public fields is dropped
  {
    const bad1 = job(); delete bad1.valid_until;
    const bad2 = job({ source_job_id: "B2" }); delete bad2.apply_url;
    const { list, status } = loadLive(async () => okRes(payload([bad1, bad2])));
    await sleep(60);
    add("H15", "job_missing_valid_until_or_required_fields_is_dropped", list.children.length === 0 && status.getAttribute("data-state") === "empty", "cards=" + list.children.length);
  }
  // H16 untrusted strings are rendered as text, never as HTML
  {
    const evil = job({ title: "<img src=x onerror=alert(1)>", employer_name: "Evil <script>alert(1)</script>" });
    const { list } = loadLive(async () => okRes(payload([evil])));
    await sleep(60);
    const card = list.children[0];
    const all = [];
    (function walk(n) { if (n && n.tagName) all.push(n); (n && n.children || []).forEach(walk); })(card);
    const hasImg = all.some((n) => n.tagName === "IMG");
    const h3 = all.find((n) => n.tagName === "H3");
    const ok = !hasImg && h3 && h3.textContent === "<img src=x onerror=alert(1)>" && !/innerHTML/.test(HOME_CODE);
    add("H16", "untrusted_text_rendered_as_text_not_html", ok, "hasImg=" + hasImg + " h3=" + (h3 && h3.textContent));
  }
  // H17 visibilitychange visible revalidates after interval
  {
    const base = Date.now();
    const j = job({ last_verified_at: new Date(base - 3600 * 1000).toISOString(), valid_until: new Date(base + 3600 * 1000).toISOString() });
    let n = 0;
    const { list, listeners, setNow } = loadLive(async () => {
      n++;
      return okRes(payload(n === 1 ? [j] : []));
    }, { startNow: base });
    await sleep(60);
    const before = list.children.length;
    setNow(base + 9000);
    (listeners.doc["visibilitychange"] || []).forEach((fn) => fn());
    await sleep(100);
    add("H17", "visibilitychange_visible_refetches_and_removes_closed", before === 1 && list.children.length === 0 && n === 2,
      "before=" + before + " after=" + list.children.length + " fetches=" + n);
  }
  // H18 card markup mirrors static contract: .job-row, is-live tag, four facts, quote
  {
    const { list } = loadLive(async () => okRes(payload([job({ compact_preferred: true })])));
    await sleep(60);
    const card = list.children[0];
    const flat = [];
    (function walk(n) { if (n && n.tagName) flat.push(n); (n && n.children || []).forEach(walk); })(card);
    const classes = flat.map((n) => n.className || "").join(" | ");
    const text = card.textContent;
    const ok = card.className === "job-row" && /job-tag is-live/.test(classes) && /job-flag/.test(classes) &&
      /Verified /.test(text) && /License requirement/.test(text) && /Decisive condition/.test(text) &&
      /Residence/.test(text) && /Schedule & time zone/.test(text) && /job-quote/.test(classes);
    add("H18", "card_markup_matches_homepage_job_row_contract", ok, classes.slice(0, 240));
  }

  const passed = results.filter((r) => r.pass).length;
  console.log(JSON.stringify({ suite: "M1.3 homepage live jobs JS harness", total: results.length, passed, failed: results.length - passed, all_passed: passed === results.length, cases: results }, null, 1));
  process.exit(passed === results.length ? 0 : 1);
}

run().catch((e) => { console.error(e); process.exit(2); });
