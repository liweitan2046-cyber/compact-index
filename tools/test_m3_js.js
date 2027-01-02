/* M3 fix + M4 harness: jobs payload trust, NLC contextual entries for
 * yes / no / not-yet, and the M3 pure helpers in remote-rn.js.
 * No external dependencies. Outputs JSON summary on the last line; exits 1 on
 * any failed check. */
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ROOT = path.resolve(__dirname, "..");
const CHECKER_PATH = path.join(ROOT, "site", "static", "checker.js");
const RN_PATH = path.join(ROOT, "site", "static", "jobs", "remote-rn.js");
const VALIDITY_PATH = path.join(ROOT, "site", "static", "jobs", "jobs-validity.js");
const DATA_PATH = path.join(ROOT, "site", "dist", "assets", "data", "checker.json");

const results = [];
function add(id, name, pass, detail) {
  results.push({ id, name, pass: !!pass, detail: detail === undefined ? "" : String(detail) });
}
function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }

const checkerSource = fs.readFileSync(CHECKER_PATH, "utf8");
const rnSource = fs.readFileSync(RN_PATH, "utf8");
const validitySource = fs.readFileSync(VALIDITY_PATH, "utf8");
const validity = require(VALIDITY_PATH);
const rn = require(RN_PATH);
const data = JSON.parse(fs.readFileSync(DATA_PATH, "utf8"));

// ---- checker.js VM loader with hook injected before the closing IIFE -------
const HOOK = `
globalThis.__M3_TEST__ = {
  canShowJobsContext: canShowJobsContext,
  jobsContextMarkup: jobsContextMarkup,
  jobsContextContent: jobsContextContent,
  jobsPayloadTrusted: jobsPayloadTrusted,
  jobsAvailable: jobsAvailable,
  attachJobsContext: attachJobsContext,
  readJobsConfig: readJobsConfig,
  anchorTag: anchorTag,
  buildResult: buildResult,
  renderResult: renderResult
};
`;
function instrumentation(src) {
  const marker = "})();";
  const idx = src.lastIndexOf(marker);
  if (idx === -1) throw new Error("closing IIFE marker missing");
  return src.slice(0, idx) + HOOK + "\n" + src.slice(idx);
}
const instrumented = instrumentation(checkerSource);

function makeContainer() {
  return {
    hidden: false,
    innerHTML: "",
    attrs: {},
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; },
    removeAttribute(k) { delete this.attrs[k]; },
    insertAdjacentHTML(pos, html) {
      if (String(pos).toLowerCase() === "beforeend") this.innerHTML += String(html);
      else this.innerHTML = String(html) + this.innerHTML;
    }
  };
}

function loadChecker(opts) {
  opts = opts || {};
  const cfg = opts.config === undefined ? null : opts.config;
  const noop = function () {};
  const sandbox = {
    console: console,
    URLSearchParams: URLSearchParams,
    Promise: Promise,
    setTimeout: setTimeout,
    clearTimeout: clearTimeout,
    document: {
      readyState: "loading",
      documentElement: { setAttribute: noop },
      addEventListener: noop,
      querySelectorAll: function () { return []; },
      querySelector: function (sel) {
        if (sel === "[data-checker-jobs]" && cfg) {
          return { textContent: JSON.stringify(cfg) };
        }
        return null;
      }
    },
    window: {
      location: { search: "", pathname: "/tools/checker/", href: "" },
      history: { replaceState: noop, pushState: noop },
      addEventListener: noop,
      CompactJobsValidity: opts.noCore ? undefined : validity
    },
    fetch: opts.fetch || function () { return Promise.reject(new Error("offline")); }
  };
  sandbox.globalThis = sandbox;
  sandbox.window.document = sandbox.document;
  vm.createContext(sandbox);
  vm.runInContext(instrumented, sandbox, { filename: "checker.js" });
  return sandbox.__M3_TEST__;
}

// ---- data lookups shared by checker tests ---------------------------------
const compacts = {};
data.compacts.forEach((c) => { compacts[c.slug] = c; });
const stateByCode = {};
data.states.forEach((s) => { stateByCode[s.code] = s; });
const recordIndex = {};
data.records.forEach((r) => { recordIndex[r.compact_slug + "|" + r.state_code] = r; });
function lookup(slug, code) {
  const base = recordIndex[slug + "|" + code];
  const st = stateByCode[code];
  if (!base || !st) return null;
  return {
    code: base.state_code, name: base.state_name, state_slug: base.state_slug, status: base.status,
    special_role: base.special_role, note: base.note, route_type: base.route_type || null,
    entry_type: base.entry_type || null, entry_label: base.entry_label || null,
    entry_note: base.entry_note || null, endorsement_note: base.endorsement_note || null,
    board_name: base.board_name || null, board_url: base.board_url || null,
    endorsement_url: base.endorsement_url || null
  };
}
function pair(compactSlug, homeCode, targetCode) {
  return { compact: compacts[compactSlug], home: lookup(compactSlug, homeCode), target: lookup(compactSlug, targetCode) };
}
const pTxFl = pair("nlc", "TX", "FL");
const pFlTx = pair("nlc", "FL", "TX");
const pTxCa = pair("nlc", "TX", "CA");
const pCaTx = pair("nlc", "CA", "TX");
const pTxTx = pair("nlc", "TX", "TX");
const pTxMa = pair("nlc", "TX", "MA");
const pTxMi = pair("nlc", "TX", "MI");
const pPsy = pair("psypact", "NY", "FL");

const SAMPLE_CFG = { mode: "sample", page: "/jobs/remote-rn/", sampleDate: "2026-12-18", sampleDateText: "December 18, 2026" };
const LIVE_CFG = { mode: "live", page: "/jobs/remote-rn/", api: "/api/jobs/remote-rn", timeoutMs: 10000, ttlHours: 48 };
const OFF_CFG = { mode: "off", page: "/jobs/remote-rn/" };

function hasJobsEntry(html) { return /class="result-jobs"/.test(html); }
function jobsBlocks(html) { return (html.match(/<div class="result-jobs"/g) || []).length; }
function anchors(html) {
  // structural parse (double or single quotes, any attribute order)
  const out = [];
  const re = /<a\b([^>]*)>([\s\S]*?)<\/a\s*>/gi;
  let m;
  while ((m = re.exec(html))) {
    const hm = /href\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))/i.exec(m[1]);
    out.push({ href: hm ? (hm[1] !== undefined ? hm[1] : (hm[2] !== undefined ? hm[2] : hm[3])) : null, text: m[2].replace(/&rarr;/g, "\u2192").trim() });
  }
  return out;
}

// ---- realistic payload fixtures (same shape as the public API) -------------
function iso(offsetMs) { return new Date(Date.now() + offsetMs).toISOString(); }
function job(overrides) {
  return Object.assign({
    employer_id: "centene", employer_name: "Centene", source_job_id: "1676761", title: "Clinical Review Nurse",
    role_family: "utilization_review", canonical_url: "https://jobs.centene.com/us/en/jobs/1676761/clinical-review-nurse/",
    apply_url: "https://centene.wd5.myworkdayjobs.com/Centene_External/job/1676761/apply",
    remote_type: "fully_remote", compact_rule: "accepted", compact_preferred: false,
    last_verified_at: iso(-3600 * 1000), valid_until: iso(47 * 3600 * 1000)
  }, overrides || {});
}
function payload(jobsArr, extra) {
  const list = jobsArr || [];
  return Object.assign({
    generated_at: iso(0),
    valid_until: list.length && list[0].valid_until ? list[0].valid_until : "",
    status: list.length ? "ok" : "empty",
    total: list.length,
    employer_count: list.length ? 1 : 0,
    jobs: list
  }, extra || {});
}
function okFetch(p) {
  return function () { return Promise.resolve({ status: 200, ok: true, json: function () { return Promise.resolve(p); } }); };
}
function httpFetch(status) {
  return function () { return Promise.resolve({ status: status, ok: false, json: function () { return Promise.resolve({ status: "unavailable", jobs: [] }); } }); };
}

// Render one NLC result in live mode with a given fetch and wait for settle.
async function liveRender(pairObj, fetchImpl, cfg) {
  const T = loadChecker({ config: cfg || LIVE_CFG, fetch: fetchImpl });
  const result = T.buildResult(pairObj.compact, pairObj.home, pairObj.target);
  const box = makeContainer();
  T.renderResult(box, result, pairObj.compact, pairObj.home, pairObj.target);
  await sleep(50);
  return { T: T, box: box, result: result };
}

async function main() {
  if (!pTxFl.home || !pTxMa.target || !pPsy.target) {
    add("C00", "fixture_pairs_available", false, "missing fixture pairs");
    return;
  }

  // ---- C01 eligibility gate: NLC cross-state yes / no / not-yet -----------
  {
    const T = loadChecker({ config: SAMPLE_CFG });
    const yes = T.buildResult(pTxFl.compact, pTxFl.home, pTxFl.target);
    const yesRev = T.buildResult(pFlTx.compact, pFlTx.home, pFlTx.target);
    const no = T.buildResult(pTxCa.compact, pTxCa.home, pTxCa.target);
    const noRev = T.buildResult(pCaTx.compact, pCaTx.home, pCaTx.target);
    const same = T.buildResult(pTxTx.compact, pTxTx.home, pTxTx.target);
    const impl = T.buildResult(pTxMa.compact, pTxMa.home, pTxMa.target);
    const pend = T.buildResult(pTxMi.compact, pTxMi.home, pTxMi.target);
    const psy = T.buildResult(pPsy.compact, pPsy.home, pPsy.target);
    const checks = [
      yes.type === "yes" && yesRev.type === "yes",
      no.type === "no" && noRev.type === "no",
      same.type === "same_state",
      impl.type === "not-yet" && pend.type === "not-yet",
      T.canShowJobsContext(yes, pTxFl.compact, SAMPLE_CFG) === true,
      T.canShowJobsContext(no, pTxCa.compact, SAMPLE_CFG) === true,
      T.canShowJobsContext(impl, pTxMa.compact, SAMPLE_CFG) === true,
      T.canShowJobsContext(pend, pTxMi.compact, SAMPLE_CFG) === true,
      T.canShowJobsContext(yes, pTxFl.compact, LIVE_CFG) === true,
      T.canShowJobsContext(no, pTxCa.compact, LIVE_CFG) === true,
      T.canShowJobsContext(impl, pTxMa.compact, LIVE_CFG) === true,
      T.canShowJobsContext(same, pTxTx.compact, SAMPLE_CFG) === false,
      T.canShowJobsContext(psy, pPsy.compact, SAMPLE_CFG) === false,
      T.canShowJobsContext(yes, pTxFl.compact, OFF_CFG) === false,
      T.canShowJobsContext(yes, pTxFl.compact, null) === false,
      T.canShowJobsContext(null, pTxFl.compact, SAMPLE_CFG) === false,
      T.jobsContextMarkup(SAMPLE_CFG, yes, pTxFl.compact, pTxFl.home, pTxFl.home) === "",
      T.jobsContextMarkup(SAMPLE_CFG, yes, pTxFl.compact, null, pTxFl.target) === ""
    ];
    add("C01", "eligibility_allows_nlc_cross_state_yes_no_not_yet_only", checks.every(Boolean),
      JSON.stringify({ yes: yes.type, no: no.type, impl: impl.type, pend: pend.type, same: same.type, psy: psy.type }));
  }

  // ---- C02 sample markup: yes / no / not-yet, double-quoted unified anchor --
  {
    const T = loadChecker({ config: SAMPLE_CFG });
    const mk = (p) => {
      const r = T.buildResult(p.compact, p.home, p.target);
      return { r: r, html: T.jobsContextMarkup(SAMPLE_CFG, r, p.compact, p.home, p.target) };
    };
    const yes = mk(pTxFl), no = mk(pTxCa), nyt = mk(pTxMa);
    const aYes = anchors(yes.html), aNo = anchors(no.html), aNyt = anchors(nyt.html);
    const baseOk = (x, kind) => x.html.indexOf("Historical research examples") !== -1 &&
      x.html.indexOf("not live openings") !== -1 && x.html.indexOf("Examples checked December 18, 2026") !== -1 &&
      x.html.indexOf('data-jobs-context="sample"') !== -1 && x.html.indexOf('data-jobs-kind="' + kind + '"') !== -1 &&
      x.html.indexOf("href='/jobs/remote-rn/'") === -1 &&
      anchors(x.html).length === 1 && anchors(x.html)[0].href === "/jobs/remote-rn/";
    const noBanned = (html) => {
      const l = html.toLowerCase();
      return ["you qualify", "you are eligible", "legally authorized", "guaranteed", "these jobs are available", "you can legally work"].every((b) => l.indexOf(b) === -1);
    };
    const ok = yes.html.indexOf("RN Job Examples") !== -1 &&
      aYes[0].text.indexOf("Compare example RN job requirements") === 0 &&
      baseOk(yes, "yes") && baseOk(no, "no") && baseOk(nyt, "not-yet") &&
      no.html.indexOf("does not change the compact pathway result above") !== -1 &&
      nyt.html.indexOf("does not change the current compact status above") !== -1 &&
      aNo[0].text.indexOf("See how example employers state license requirements") === 0 &&
      aNyt[0].text.indexOf("See how example employers state license requirements") === 0 &&
      noBanned(yes.html) && noBanned(no.html) && noBanned(nyt.html);
    add("C02", "sample_markup_yes_no_not_yet_dated_examples_unified_anchor", ok,
      `yes=${aYes[0] && aYes[0].text} no=${aNo[0] && aNo[0].text} nyt=${aNyt[0] && aNyt[0].text}`);
  }

  // ---- C03 live markup: yes / no / not-yet neutral copy --------------------
  {
    const T = loadChecker({ config: LIVE_CFG });
    const mk = (p) => {
      const r = T.buildResult(p.compact, p.home, p.target);
      return { r: r, html: T.jobsContextMarkup(LIVE_CFG, r, p.compact, p.home, p.target) };
    };
    const yes = mk(pTxFl), no = mk(pTxCa), nyt = mk(pTxMa);
    const banned = ["you qualify", "you are eligible", "legally authorized", "guaranteed", "these jobs are available", "you can legally work", "historical research"];
    const bad = [];
    [yes, no, nyt].forEach((x) => {
      const l = x.html.toLowerCase();
      banned.forEach((b) => { if (l.indexOf(b) !== -1) bad.push(b); });
      if (anchors(x.html).length !== 1 || anchors(x.html)[0].href !== "/jobs/remote-rn/") bad.push("anchor");
      if (x.html.indexOf("href='/jobs/remote-rn/'") !== -1) bad.push("single-quote");
    });
    const ok = yes.html.indexOf("Compare remote RN job requirements") !== -1 &&
      yes.html.indexOf("Check how employers describe license requirements, residency restrictions and schedules.") !== -1 &&
      no.html.indexOf("Check whether employers require a separate state license") !== -1 &&
      no.html.indexOf("A compact pathway is not available for this state pair.") !== -1 &&
      no.html.indexOf("does not change the compact pathway result above") !== -1 &&
      no.html.indexOf("does not imply extra practice authority") !== -1 &&
      nyt.html.indexOf("Research employer license and schedule requirements") !== -1 &&
      nyt.html.indexOf("The compact pathway is not yet available for this state pair.") !== -1 &&
      nyt.html.indexOf("does not change the status above") !== -1 &&
      nyt.html.indexOf("does not mean practice authority is open") !== -1 &&
      yes.html.indexOf('data-jobs-kind="yes"') !== -1 &&
      no.html.indexOf('data-jobs-kind="no"') !== -1 &&
      nyt.html.indexOf('data-jobs-kind="not-yet"') !== -1 &&
      bad.length === 0;
    add("C03", "live_markup_yes_no_not_yet_neutral_and_bounded", ok, `bad=${bad.join(",")}`);
  }

  // ---- C04 sample renderResult appends one entry after policy links ---------
  {
    const T = loadChecker({ config: SAMPLE_CFG });
    const r = T.buildResult(pTxFl.compact, pTxFl.home, pTxFl.target);
    const box = makeContainer();
    T.renderResult(box, r, pTxFl.compact, pTxFl.home, pTxFl.target);
    const all = anchors(box.innerHTML);
    const unique = Object.keys(r.links.reduce((acc, l) => { acc[l.href] = 1; return acc; }, {})).length;
    const ok = jobsBlocks(box.innerHTML) === 1 && box.getAttribute("data-jobs-context") === "sample" &&
      all.length === unique + 1 && all[all.length - 1].href === "/jobs/remote-rn/" &&
      all[all.length - 1].text.indexOf("Compare example RN job requirements") === 0 &&
      box.innerHTML.indexOf("result-links") !== -1 &&
      box.innerHTML.indexOf('href="/jobs/remote-rn/"') !== -1;
    add("C04", "sample_result_renders_single_context_entry_after_result_links", ok, `anchors=${all.length} unique=${unique}`);
  }

  // ---- C05 non-NLC / same-state render nothing ------------------------------
  {
    const T = loadChecker({ config: SAMPLE_CFG });
    const psy = T.buildResult(pPsy.compact, pPsy.home, pPsy.target);
    const b1 = makeContainer();
    T.renderResult(b1, psy, pPsy.compact, pPsy.home, pPsy.target);
    const same = T.buildResult(pTxTx.compact, pTxTx.home, pTxTx.target);
    const b2 = makeContainer();
    T.renderResult(b2, same, pTxTx.compact, pTxTx.home, pTxTx.target);
    const ok = !hasJobsEntry(b1.innerHTML) && b1.getAttribute("data-jobs-context") === "" &&
      !hasJobsEntry(b2.innerHTML) && b2.getAttribute("data-jobs-context") === "";
    add("C05", "non_nlc_and_same_state_never_render_jobs_entry", ok, b1.getAttribute("data-jobs-context") + "/" + b2.getAttribute("data-jobs-context"));
  }

  // ---- C06 sample render for no / not-yet keeps policy result intact --------
  {
    const T = loadChecker({ config: SAMPLE_CFG });
    const checks = [pTxCa, pCaTx, pTxMa, pTxMi].map((p) => {
      const r = T.buildResult(p.compact, p.home, p.target);
      const box = makeContainer();
      T.renderResult(box, r, p.compact, p.home, p.target);
      const all = anchors(box.innerHTML);
      const linkBlock = /<div class="result-links">([\s\S]*?)<\/div>/.exec(box.innerHTML);
      const policyAnchors = linkBlock ? anchors(linkBlock[1]) : [];
      const unique = Object.keys(r.links.reduce((acc, l) => { acc[l.href] = 1; return acc; }, {})).length;
      return jobsBlocks(box.innerHTML) === 1 && box.getAttribute("data-jobs-context") === "sample" &&
        box.innerHTML.indexOf(r.verdict.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").slice(0, 20)) !== -1 &&
        policyAnchors.length === unique &&
        all.length >= unique + 1 && all[all.length - 1].href === "/jobs/remote-rn/" &&
        box.innerHTML.indexOf('data-jobs-kind="' + r.type + '"') !== -1;
    });
    add("C06", "sample_no_and_not_yet_render_one_neutral_entry_and_keep_policy_result", checks.every(Boolean), checks.join(","));
  }

  // ---- C07 off mode config ignored -----------------------------------------
  {
    const T = loadChecker({ config: OFF_CFG });
    const r = T.buildResult(pTxFl.compact, pTxFl.home, pTxFl.target);
    const box = makeContainer();
    T.renderResult(box, r, pTxFl.compact, pTxFl.home, pTxFl.target);
    add("C07", "off_mode_config_is_ignored_and_renders_no_entry", T.readJobsConfig() === null && !hasJobsEntry(box.innerHTML), String(T.readJobsConfig()));
  }

  // ---- C08 live valid payload (>=1 valid job) shows entry for yes/no/not-yet
  {
    const r1 = await liveRender(pTxFl, okFetch(payload([job()])));
    const r2 = await liveRender(pTxCa, okFetch(payload([job()])));
    const r3 = await liveRender(pTxMa, okFetch(payload([job()])));
    const ok = [r1, r2, r3].every((x) => jobsBlocks(x.box.innerHTML) === 1 && x.box.getAttribute("data-jobs-context") === "live") &&
      r1.box.innerHTML.indexOf("Compare remote RN job requirements") !== -1 &&
      r2.box.innerHTML.indexOf("Check whether employers require a separate state license") !== -1 &&
      r3.box.innerHTML.indexOf("Research employer license and schedule requirements") !== -1 &&
      r1.box.innerHTML.indexOf('data-jobs-kind="yes"') !== -1 &&
      r2.box.innerHTML.indexOf('data-jobs-kind="no"') !== -1 &&
      r3.box.innerHTML.indexOf('data-jobs-kind="not-yet"') !== -1;
    add("C08", "live_valid_payload_renders_entry_for_yes_no_not_yet", ok, [r1, r2, r3].map((x) => x.box.getAttribute("data-jobs-context")).join(","));
  }

  // ---- C09 live HTTP 503 hides entry and keeps policy result ----------------
  {
    const r = await liveRender(pTxFl, httpFetch(503));
    const ok = r.box.getAttribute("data-jobs-context") === "unavailable" && !hasJobsEntry(r.box.innerHTML) &&
      r.box.innerHTML.indexOf("result-verdict") !== -1 && r.box.innerHTML.indexOf(r.result.verdict.slice(0, 24)) !== -1;
    add("C09", "live_http_503_unavailable_and_policy_result_kept", ok, r.box.getAttribute("data-jobs-context"));
  }

  // ---- C10 live timeout (short cfg timeout) --------------------------------
  {
    const hang = function () { return new Promise(function () {}); };
    const cfg = Object.assign({}, LIVE_CFG, { timeoutMs: 30 });
    const started = Date.now();
    const r = await liveRender(pTxFl, hang, cfg);
    const elapsed = Date.now() - started;
    const ok = r.box.getAttribute("data-jobs-context") === "unavailable" && !hasJobsEntry(r.box.innerHTML) &&
      r.box.innerHTML.indexOf("result-verdict") !== -1 && elapsed < 2000;
    add("C10", "live_timeout_hides_entry_and_keeps_policy_result", ok, "elapsed_ms=" + elapsed);
  }

  // ---- C11 stale async response cannot attach after result changes ----------
  {
    let release = null;
    const deferredFetch = function () {
      return new Promise(function (resolve) { release = function () { resolve({ status: 200, ok: true, json: function () { return Promise.resolve(payload([job()])); } }); }; });
    };
    const T = loadChecker({ config: LIVE_CFG, fetch: deferredFetch });
    const yes = T.buildResult(pTxFl.compact, pTxFl.home, pTxFl.target);
    const same = T.buildResult(pTxTx.compact, pTxTx.home, pTxTx.target);
    const box = makeContainer();
    T.renderResult(box, yes, pTxFl.compact, pTxFl.home, pTxFl.target);
    // user switches to a same-state result before the feed answers
    T.renderResult(box, same, pTxTx.compact, pTxTx.home, pTxTx.target);
    if (release) release();
    await sleep(30);
    const ok = !hasJobsEntry(box.innerHTML) && box.getAttribute("data-result-type") === "same_state" && box.getAttribute("data-jobs-context") === "";
    add("C11", "stale_live_response_cannot_attach_after_result_changes", ok, `type=${box.getAttribute("data-result-type")} ctx=${box.getAttribute("data-jobs-context")}`);
  }

  // ---- C12 late response after switching to another eligible result --------
  {
    let releaseYes = null, releaseNo = null;
    let call = 0;
    const stagedFetch = function () {
      call++;
      if (call === 1) {
        return new Promise(function (resolve) { releaseYes = function (p) { resolve({ status: 200, ok: true, json: function () { return Promise.resolve(p); } }); }; });
      }
      return new Promise(function (resolve) { releaseNo = function (p) { resolve({ status: 200, ok: true, json: function () { return Promise.resolve(p); } }); }; });
    };
    const T = loadChecker({ config: LIVE_CFG, fetch: stagedFetch });
    const yes = T.buildResult(pTxFl.compact, pTxFl.home, pTxFl.target);
    const no = T.buildResult(pTxCa.compact, pTxCa.home, pTxCa.target);
    const box = makeContainer();
    T.renderResult(box, yes, pTxFl.compact, pTxFl.home, pTxFl.target);
    T.renderResult(box, no, pTxCa.compact, pTxCa.home, pTxCa.target);
    if (releaseNo) releaseNo(payload([job()]));
    await sleep(20);
    if (releaseYes) releaseYes(payload([job()]));
    await sleep(20);
    const ok = jobsBlocks(box.innerHTML) === 1 && box.getAttribute("data-jobs-context") === "live" &&
      box.getAttribute("data-result-type") === "no" &&
      box.innerHTML.indexOf("Check whether employers require a separate state license") !== -1 &&
      box.innerHTML.indexOf("Compare remote RN job requirements") === -1;
    add("C12", "late_yes_response_cannot_overwrite_newer_no_entry", ok, `blocks=${jobsBlocks(box.innerHTML)} ctx=${box.getAttribute("data-jobs-context")}`);
  }

  // ---- C13 payload trust matrix (15 required regressions) -------------------
  {
    const T = loadChecker({ config: LIVE_CFG });
    const soon = iso(47 * 3600 * 1000);
    const cases = [
      ["http200_empty_object", payload([{}], { total: 1, employer_count: 1, valid_until: soon }), false],
      ["http200_all_expired", payload([job({ last_verified_at: iso(-3600 * 1000), valid_until: iso(-1000) })]), false],
      ["http200_missing_fields", payload([job({ title: "", apply_url: "" })]), false],
      ["http200_missing_employer_id", payload([job({ employer_id: "" })]), false],
      ["status_empty", payload([], { status: "empty", generated_at: iso(0), valid_until: "" }), false],
      ["status_degraded", payload([], { status: "degraded", generated_at: iso(0), valid_until: "" }), false],
      ["status_unavailable", payload([], { status: "unavailable", generated_at: iso(0), valid_until: "" }), false],
      ["unknown_status", payload([job()], { status: "mystery" }), false],
      ["generated_future", payload([job()], { generated_at: iso(2 * 3600 * 1000) }), false],
      ["generated_stale", payload([job()], { generated_at: iso(-49 * 3600 * 1000) }), false],
      ["generated_invalid", payload([job()], { generated_at: "not-a-date" }), false],
      ["future_verified", payload([job({ last_verified_at: iso(2 * 3600 * 1000), valid_until: iso(48 * 3600 * 1000) })]), false],
      ["http_503", null, false, "http"],
      ["illegal_apply_http", payload([job({ apply_url: "http://insecure.example/apply" })]), false],
      ["illegal_apply_javascript", payload([job({ apply_url: "javascript:alert(1)" })]), false],
      ["illegal_canonical", payload([job({ canonical_url: "javascript:alert(1)" })]), false],
      ["bad_total", payload([job()], { total: 2 }), false],
      ["empty_with_jobs", payload([job()], { status: "empty" }), false],
      ["partial_valid_one_expired", payload([job(), job({ source_job_id: "OLD-1", last_verified_at: iso(-3600 * 1000), valid_until: iso(-1000) })]), true],
      ["valid_single_job", payload([job()]), true]
    ];
    const bad = [];
    cases.forEach((c) => {
      const p = c[1];
      const got = T.jobsPayloadTrusted(p, 48 * 3600 * 1000);
      if (got !== c[2]) bad.push(c[0] + ":" + got);
    });
    // Envelope evaluation reasons from the shared core
    const reasons = {
      empty_objects: validity.evaluatePayload(payload([{}], { total: 1, employer_count: 1, valid_until: soon }), Date.now(), 48 * 3600 * 1000).reason,
      all_expired: validity.evaluatePayload(payload([job({ valid_until: iso(-1000) })]), Date.now(), 48 * 3600 * 1000).reason,
      empty: validity.evaluatePayload(payload([], { status: "empty", generated_at: iso(0), valid_until: "" }), Date.now(), 48 * 3600 * 1000).reason,
      degraded: validity.evaluatePayload(payload([], { status: "degraded" }), Date.now(), 48 * 3600 * 1000).reason,
      unavailable: validity.evaluatePayload(payload([], { status: "unavailable" }), Date.now(), 48 * 3600 * 1000).reason,
      unknown: validity.evaluatePayload(payload([job()], { status: "mystery" }), Date.now(), 48 * 3600 * 1000).reason,
      partial: validity.evaluatePayload(payload([job(), job({ source_job_id: "OLD-1", valid_until: iso(-1000) })]), Date.now(), 48 * 3600 * 1000)
    };
    const reasonsOk = reasons.empty_objects === "no_valid_jobs" && reasons.all_expired === "no_valid_jobs" &&
      reasons.empty === "empty" && reasons.degraded === "degraded" && reasons.unavailable === "unavailable" &&
      reasons.unknown === "unknown_status" && reasons.partial.usable === true && reasons.partial.validCount === 1 &&
      reasons.partial.jobs.length === 1 && reasons.partial.jobs[0].source_job_id === "1676761";
    add("C13", "payload_trust_rejects_empty_expired_missing_bad_status_bad_time_http503_illegal_links_and_accepts_partial_or_valid", bad.length === 0 && reasonsOk,
      `bad=${bad.join(",")} reasons=${JSON.stringify(reasons, (k, v) => (k === "jobs" ? undefined : v))}`);
  }

  // ---- C14 each untrusted condition hides the live entry --------------------
  {
    const soon = iso(47 * 3600 * 1000);
    const states = [
      ["jobs_empty_object", okFetch(payload([{}], { total: 1, employer_count: 1, valid_until: soon }))],
      ["all_expired", okFetch(payload([job({ last_verified_at: iso(-3600 * 1000), valid_until: iso(-1000) })]))],
      ["missing_fields", okFetch(payload([job({ title: "", apply_url: "" })]))],
      ["status_empty", okFetch(payload([], { status: "empty", generated_at: iso(0), valid_until: "" }))],
      ["status_degraded", okFetch(payload([], { status: "degraded" }))],
      ["status_unavailable", okFetch(payload([], { status: "unavailable" }))],
      ["unknown_status", okFetch(payload([job()], { status: "mystery" }))],
      ["generated_future", okFetch(payload([job()], { generated_at: iso(2 * 3600 * 1000) }))],
      ["future_verified", okFetch(payload([job({ last_verified_at: iso(2 * 3600 * 1000), valid_until: iso(48 * 3600 * 1000) })]))],
      ["illegal_apply_http", okFetch(payload([job({ apply_url: "http://insecure.example/apply" })]))],
      ["illegal_apply_javascript", okFetch(payload([job({ apply_url: "javascript:alert(1)" })]))],
      ["http_503", httpFetch(503)]
    ];
    const bad = [];
    for (const s of states) {
      const r = await liveRender(pTxCa, s[1]);
      if (r.box.getAttribute("data-jobs-context") !== "unavailable" || hasJobsEntry(r.box.innerHTML) ||
          r.box.innerHTML.indexOf("result-verdict") === -1 || r.box.getAttribute("data-result-type") !== "no") {
        bad.push(s[0] + ":" + r.box.getAttribute("data-jobs-context"));
      }
    }
    // partial valid data still shows the entry
    const partial = await liveRender(pTxCa, okFetch(payload([job(), job({ source_job_id: "OLD-1", valid_until: iso(-1000) })])));
    const okPartial = partial.box.getAttribute("data-jobs-context") === "live" && jobsBlocks(partial.box.innerHTML) === 1 &&
      partial.box.innerHTML.indexOf("Check whether employers require a separate state license") !== -1;
    add("C14", "untrusted_live_payloads_hide_entry_and_keep_policy_result_partial_valid_shows", bad.length === 0 && okPartial,
      `bad=${bad.join(",")} partial=${partial.box.getAttribute("data-jobs-context")}`);
  }

  // ---- C15 missing shared core fails closed ---------------------------------
  {
    const T = loadChecker({ config: LIVE_CFG, noCore: true, fetch: okFetch(payload([job()])) });
    const r = T.buildResult(pTxFl.compact, pTxFl.home, pTxFl.target);
    const box = makeContainer();
    T.renderResult(box, r, pTxFl.compact, pTxFl.home, pTxFl.target);
    await sleep(30);
    add("C15", "missing_validity_core_fails_closed_without_entry", box.getAttribute("data-jobs-context") === "unavailable" && !hasJobsEntry(box.innerHTML) && box.innerHTML.indexOf("result-verdict") !== -1, box.getAttribute("data-jobs-context"));
  }

  // ---- C16 checker.js source contract (no quoting hack, unified anchor) -----
  {
    const src = checkerSource;
    const lower = src.toLowerCase();
    const tokens = ["data-checker-reset", "data-checker-jobs", "result-jobs", "Compare example RN job requirements",
      "Compare remote RN job requirements", "Check whether employers require a separate state license",
      "Research employer license and schedule requirements", "anchorTag(", "resetForm", "applyLocation",
      "popstate", "pageshow", "data-jobs-context", "evaluatePayload", "jobsPayloadTrusted"];
    const missing = tokens.filter((t) => src.indexOf(t) === -1);
    const banned = ["you qualify for these jobs", "you can legally work in this state", "these jobs are available to you"];
    const leaked = banned.filter((b) => lower.indexOf(b) !== -1);
    const quoteHack = src.indexOf("href=\\'") !== -1 || src.indexOf("on purpose: the 15,606") !== -1 || src.indexOf("/<a href=\"/") !== -1;
    add("C16", "checker_source_contract_unified_anchor_no_quote_workaround", missing.length === 0 && leaked.length === 0 && !quoteHack,
      `missing=${missing.join(",")} leaked=${leaked.join(",")} quoteHack=${quoteHack}`);
  }

  // ---- C17 anchorTag is uniform (double-quoted, fixed order, escaped) -------
  {
    const T = loadChecker({ config: SAMPLE_CFG });
    const html = T.anchorTag("/jobs/remote-rn/?a=1&b='x'", "Label &rarr;");
    const a = anchors(html);
    const ok = html.indexOf('<a href="/jobs/remote-rn/?a=1&amp;b=&#39;x&#39;">Label &rarr;</a>') === 0 &&
      a.length === 1 && a[0].href === "/jobs/remote-rn/?a=1&amp;b=&#39;x&#39;";
    add("C17", "anchor_tag_single_uniform_html_generator", ok, html);
  }

  // ---- R01 remote-rn licenseStatesFor ---------------------------------------
  {
    const ok = JSON.stringify(rn.licenseStatesFor({ specified_licenses: "Active RN license in Texas" })) === JSON.stringify(["TX"]) &&
      JSON.stringify(rn.licenseStatesFor({ specified_licenses: "Compact RN license or California license" })) === JSON.stringify(["CA"]) &&
      JSON.stringify(rn.licenseStatesFor({ specified_licenses: "Active RN license" })) === JSON.stringify([]) &&
      JSON.stringify(rn.licenseStatesFor({ specified_licenses: "RN license in IN" })) === JSON.stringify([]) &&
      JSON.stringify(rn.licenseStatesFor({ specified_licenses: "New York or New Jersey RN" })) === JSON.stringify(["NJ", "NY"]);
    add("R01", "license_state_names_detected_without_two_letter_false_positives", ok,
      JSON.stringify([rn.licenseStatesFor({ specified_licenses: "Active RN license in Texas" }), rn.licenseStatesFor({ specified_licenses: "RN license in IN" })]));
  }

  // ---- R02 stored view round-trip / sanitising -------------------------------
  {
    const at = 1000000;
    const raw = rn.buildStoredView("?sort=posted", 420, at, ["rn-detail-a-1", "rn-detail-a-1", "bad id", "rn-detail-b-2"]);
    const okView = rn.sanitizeStoredView(raw, "?sort=posted", at + 5000);
    const wrongSearch = rn.sanitizeStoredView(raw, "?sort=verified", at + 5000);
    const stale = rn.sanitizeStoredView(raw, "?sort=posted", at + 6 * 3600 * 1000 + 1);
    const future = rn.sanitizeStoredView(raw, "?sort=posted", at - 1000);
    const badJson = rn.sanitizeStoredView("{oops", "?sort=posted", at);
    const ok = okView && okView.scrollY === 420 && okView.expanded.length === 2 &&
      okView.expanded[0] === "rn-detail-a-1" && okView.expanded[1] === "rn-detail-b-2" &&
      wrongSearch === null && stale === null && future === null && badJson === null;
    add("R02", "stored_view_roundtrip_drops_bad_ids_wrong_query_stale_and_future", ok, JSON.stringify(okView));
  }

  // ---- R03 expired job ids never keep expanded state -------------------------
  {
    const validJobs = [{ employer_id: "acme", source_job_id: "1" }, { employer_id: "acme", source_job_id: "2" }];
    const ids = rn.cleanExpandedIds(["rn-detail-acme--1", "rn-detail-expired--9", 42, "rn-detail-acme--1"], validJobs);
    const ok = JSON.stringify(ids) === JSON.stringify(["rn-detail-acme--1"]) && rn.domIdFor({ employer_id: "acme", source_job_id: "1" }) === "rn-detail-acme--1";
    add("R03", "expanded_ids_filtered_to_currently_valid_jobs", ok, JSON.stringify(ids));
  }

  // ---- R04 remote-rn.js source contract for reverse links + persistence -----
  {
    const src = rnSource;
    const lower = src.toLowerCase();
    const needles = ["/method/#jobs-data", "How listings are checked", "licenseStatesFor", "buildStoredView", "sanitizeStoredView",
      "cleanExpandedIds", "applyStoredExpanded", "compact-rn-jobs-view", "validPublicJobs", "evaluatePayload"];
    const missing = needles.filter((n) => src.indexOf(n) === -1);
    const banned = ["you qualify", "you are eligible", "legally authorized", "anywhere", "open now", "currently hiring"];
    const hit = banned.filter((b) => lower.indexOf(b) !== -1);
    add("R04", "remote_rn_reverse_links_and_view_persistence_contract", missing.length === 0 && hit.length === 0, `missing=${missing.join(",")} banned=${hit.join(",")}`);
  }

  // ---- R05 reverse link copy is generated from state name data --------------
  {
    const s = rnSource;
    const ok = s.indexOf("Employer license wording names ") !== -1 &&
      s.indexOf("separate from any residence restriction") !== -1 &&
      s.indexOf('text: "Read " + (stateNames[lcode] || lcode) + " licensing rules (license wording)"') !== -1 &&
      s.indexOf('health listings') === -1;
    add("R05", "detail_separates_license_state_wording_from_residence_limits", ok, "");
  }

  // ---- R06 shared validity core exposes the trust API ------------------------
  {
    const ok = typeof validity.evaluatePayload === "function" && typeof validity.validPublicJobs === "function" &&
      typeof validity.jobTrusted === "function" && typeof validity.MAX_CLOCK_SKEW_MS === "number" &&
      typeof validity.ttlMsFrom === "function";
    add("R06", "jobs_validity_core_exposes_shared_payload_trust_api", ok, Object.keys(validity).join(","));
  }

  // ---- Wave 2 rework: remote-rn.js browser behaviour (fake DOM) -------------
  const RN_DOM = (function () {
    let activeDoc = null;
    function matchesSel(el, sel) {
      if (!el || el.nodeType !== 1) return false;
      sel = String(sel).trim();
      if (sel.indexOf(",") !== -1) return sel.split(",").some(function (s) { return matchesSel(el, s); });
      if (sel.charAt(0) === ".") return (" " + (el.className || "") + " ").indexOf(" " + sel.slice(1) + " ") !== -1;
      const m = /^([a-z0-9]+)?(?:\[([a-z0-9-]+)(?:="([^"]*)")?\])?$/.exec(sel);
      if (!m) return false;
      if (m[1] && el.tagName !== m[1].toUpperCase()) return false;
      if (m[2]) {
        const v = el.getAttribute(m[2]);
        if (m[3] !== undefined) return v === m[3];
        return v !== null;
      }
      return !!m[1];
    }
    function findAll(root, sel) {
      const out = [];
      const walk = function (node) {
        (node.children || []).forEach(function (c) {
          if (c && c.nodeType === 1) {
            if (matchesSel(c, sel)) out.push(c);
            walk(c);
          }
        });
      };
      walk(root);
      return out;
    }
    function makeEl(tag) {
      const el = {
        tagName: String(tag || "div").toUpperCase(),
        nodeType: 1,
        children: [],
        attrs: {},
        className: "",
        value: "",
        checked: false,
        disabled: false,
        hidden: false,
        open: false,
        style: {},
        parentNode: null,
        nextSibling: null,
        _text: "",
        _listeners: {}
      };
      el.classList = {
        add: function (c) {
          const s = el.className ? el.className.split(/\s+/).filter(Boolean) : [];
          if (s.indexOf(c) === -1) s.push(c);
          el.className = s.join(" ");
        },
        remove: function (c) {
          el.className = (el.className ? el.className.split(/\s+/).filter(function (x) { return x && x !== c; }) : []).join(" ");
        },
        contains: function (c) {
          return (" " + (el.className || "") + " ").indexOf(" " + c + " ") !== -1;
        }
      };
      el.setAttribute = function (k, v) { if (k === "class") el.className = String(v); else el.attrs[k] = String(v); };
      el.getAttribute = function (k) {
        if (k === "class") return el.className || null;
        return Object.prototype.hasOwnProperty.call(el.attrs, k) ? el.attrs[k] : null;
      };
      el.removeAttribute = function (k) { delete el.attrs[k]; };
      el.appendChild = function (c) { if (c && typeof c === "object") c.parentNode = el; el.children.push(c); return c; };
      el.insertBefore = function (c, ref) {
        if (c && typeof c === "object") c.parentNode = el;
        const i = el.children.indexOf(ref);
        if (i === -1) el.children.push(c); else el.children.splice(i, 0, c);
        return c;
      };
      el.removeChild = function (c) {
        const i = el.children.indexOf(c);
        if (i !== -1) el.children.splice(i, 1);
        if (c) c.parentNode = null;
        return c;
      };
      el.addEventListener = function (t, fn) { (el._listeners[t] = el._listeners[t] || []).push(fn); };
      el.dispatch = function (t, ev) {
        const e = ev || { preventDefault: function () {}, target: el };
        (el._listeners[t] || []).forEach(function (fn) { fn.call(el, e); });
      };
      el.focus = function () {
        el._focusCount = (el._focusCount || 0) + 1;
        if (activeDoc) activeDoc.activeElement = el;
      };
      el.select = function () {};
      el.scrollIntoView = function () {};
      el.getBoundingClientRect = function () { return { top: 0, left: 0 }; };
      el.contains = function (n) {
        if (n === el) return true;
        return el.children.some(function (c) { return c && c.contains && c.contains(n); });
      };
      el.closest = function (sel) {
        let cur = el;
        while (cur) {
          if (cur.nodeType === 1 && matchesSel(cur, sel)) return cur;
          cur = cur.parentNode;
        }
        return null;
      };
      el.querySelector = function (sel) { const all = findAll(el, sel); return all.length ? all[0] : null; };
      el.querySelectorAll = function (sel) { return findAll(el, sel); };
      Object.defineProperty(el, "textContent", {
        get: function () {
          return el._text + el.children.map(function (c) {
            if (typeof c === "string") return c;
            if (!c) return "";
            if (!c.tagName) return c.textContent || "";
            return (c._text || "") + c.children.map(function (cc) { return typeof cc === "string" ? cc : ""; }).join("");
          }).join("");
        },
        set: function (v) { el._text = String(v); el.children = []; }
      });
      return el;
    }
    function makeSignal() {
      const sig = { aborted: false, reason: null, _l: {} };
      sig.addEventListener = function (t, fn) { if (t === "abort") (sig._l.abort = sig._l.abort || []).push(fn); };
      sig.removeEventListener = function (t, fn) {
        if (t === "abort" && sig._l.abort) sig._l.abort = sig._l.abort.filter(function (x) { return x !== fn; });
      };
      sig._fire = function () { (sig._l.abort || []).slice().forEach(function (fn) { fn(); }); };
      return sig;
    }
    function FakeAbortController() {
      this.signal = makeSignal();
      this.aborted = false;
    }
    FakeAbortController.prototype.abort = function () {
      if (this.signal.aborted) return;
      this.aborted = true;
      this.signal.aborted = true;
      this.signal._fire();
    };
    function liveJob() {
      const now = Date.now();
      return {
        employer_id: "acme", employer_name: "Acme Health", source_job_id: "1",
        title: "Utilization Review Nurse", role_family: "utilization_review",
        canonical_url: "https://jobs.acme.example/1/x/",
        apply_url: "https://jobs.acme.example/1/apply",
        remote_type: "fully_remote", compact_rule: "accepted", compact_preferred: false,
        specified_licenses: "Compact RN license",
        residence_rule: "not_stated", residence_scope: "not_stated", residence_parse_status: "not_stated",
        allowed_residence_state_codes: [], excluded_residence_state_codes: [],
        work_timezone: "Eastern Time", weekend_rule: "unclear",
        required_experience: "2+ years", posted_at: "2026-12-08",
        salary_text: "USD 40/hr", location_label: "Remote",
        last_verified_at: new Date(now - 60 * 1000).toISOString(),
        valid_until: new Date(now + 24 * 3600 * 1000).toISOString(),
      };
    }
    function livePayload(job) {
      const now = Date.now();
      return {
        generated_at: new Date(now).toISOString(),
        valid_until: new Date(now + 24 * 3600 * 1000).toISOString(),
        status: "ok", total: 1, employer_count: 1, jobs: [job],
      };
    }
    function flush(ms) {
      return new Promise(function (resolve) {
        let n = 0;
        const tick = function () {
          n++;
          if (n > 8) { setTimeout(resolve, ms || 5); return; }
          Promise.resolve().then(tick);
        };
        tick();
      });
    }
    function loadRn(opts) {
      opts = opts || {};
      const RealDate = Date;
      let offset = 0;
      function FakeDate() {
        const args = Array.prototype.slice.call(arguments);
        if (!args.length) return new RealDate(RealDate.now() + offset);
        return new (Function.prototype.bind.apply(RealDate, [null].concat(args)))();
      }
      FakeDate.now = function () { return RealDate.now() + offset; };
      FakeDate.parse = RealDate.parse;
      FakeDate.UTC = RealDate.UTC;
      FakeDate.prototype = RealDate.prototype;

      const els = {
        browser: makeEl("section"),
        list: makeEl("div"), state: makeEl("div"), count: makeEl("p"), summary: makeEl("p"),
        active: makeEl("div"), fields: makeEl("div"), form: makeEl("form"), toggle: makeEl("button"),
        badge: makeEl("span"), search: makeEl("input"), sort: makeEl("select"),
        clearAll: makeEl("button"), done: makeEl("button"), quick: makeEl("div"),
        compareBar: makeEl("div"), comparePanel: makeEl("div"), compareStatus: makeEl("p"),
      };
      els.toggle.setAttribute("aria-expanded", "false");
      els.compareBar.setAttribute("data-jobs-compare-bar", "");
      els.comparePanel.setAttribute("data-jobs-compare-panel", "");
      const selMap = {
        "[data-jobs-list]": els.list, "[data-jobs-state]": els.state, "[data-jobs-count]": els.count,
        "[data-jobs-active]": els.active, "[data-jobs-filter-fields]": els.fields,
        "[data-jobs-filters]": els.form, "[data-jobs-filter-toggle]": els.toggle,
        "[data-jobs-filter-badge]": els.badge, "[data-jobs-search]": els.search,
        "[data-jobs-sort]": els.sort, "[data-jobs-clear-all]": els.clearAll,
        "[data-jobs-filter-done]": els.done, "[data-jobs-quick-filters]": els.quick,
        "[data-jobs-compare-bar]": els.compareBar, "[data-jobs-compare-panel]": els.comparePanel,
        "[data-jobs-compare-status]": els.compareStatus,
      };
      const browserAttrs = Object.assign({
        "data-jobs-mode": opts.mode || "live",
        "data-jobs-api": "/api/jobs/remote-rn",
        "data-jobs-ttl-hours": "48",
        "data-jobs-refresh-minutes": "5",
        "data-jobs-timeout-ms": "30000",
      }, opts.browserAttrs || {});
      els.browser.getAttribute = function (k) {
        return Object.prototype.hasOwnProperty.call(browserAttrs, k) ? browserAttrs[k] : null;
      };
      els.browser.setAttribute = function (k, v) { browserAttrs[k] = String(v); };
      els.browser.querySelector = function (sel) {
        return Object.prototype.hasOwnProperty.call(selMap, sel) ? selMap[sel] : null;
      };

      const docListeners = {};
      const winListeners = {};
      const bodyEl = makeEl("body");
      const document = {
        readyState: "complete",
        visibilityState: "visible",
        documentElement: makeEl("html"),
        body: bodyEl,
        activeElement: bodyEl,
        createElement: function (tag) { return makeEl(tag); },
        createTextNode: function (t) { return { nodeType: 3, textContent: String(t), _text: String(t), children: [] }; },
        querySelector: function (sel) {
          if (sel === "[data-jobs-browser]") return els.browser;
          if (sel === "[data-jobs-summary]") return els.summary;
          if (sel === "[data-jobs-data]" && opts.embeddedJobs) return { textContent: JSON.stringify(opts.embeddedJobs) };
          return null;
        },
        querySelectorAll: function () { return []; },
        addEventListener: function (t, fn) { (docListeners[t] = docListeners[t] || []).push(fn); },
      };
      activeDoc = document;
      const fetchCalls = [];
      const fetchImpl = function (url, init) {
        const call = { url: url, signal: init && init.signal, resolve: null, reject: null };
        call.promise = new Promise(function (res, rej) { call.resolve = res; call.reject = rej; });
        fetchCalls.push(call);
        return call.promise;
      };
      const storage = {
        _m: {},
        getItem: function (k) { return Object.prototype.hasOwnProperty.call(this._m, k) ? this._m[k] : null; },
        setItem: function (k, v) { this._m[k] = String(v); },
        removeItem: function (k) { delete this._m[k]; },
      };
      const root = {
        location: { pathname: "/jobs/remote-rn/", search: opts.search || "", hash: "", origin: "https://compactindex.com", href: "https://compactindex.com/jobs/remote-rn/" },
        history: { state: null, replaceState: function () {}, pushState: function () {} },
        navigator: {},
        innerWidth: 1200,
        scrollY: 0,
        pageYOffset: 0,
        scrollTo: function () {},
        addEventListener: function (t, fn) { (winListeners[t] = winListeners[t] || []).push(fn); },
        CompactJobsValidity: validity,
        AbortController: FakeAbortController,
      };
      const timers = [];
      const sandbox = {
        window: root,
        self: root,
        document: document,
        fetch: fetchImpl,
        AbortController: FakeAbortController,
        URL: URL,
        URLSearchParams: URLSearchParams,
        Date: FakeDate,
        Promise: Promise,
        sessionStorage: storage,
        console: console,
        setTimeout: function (fn, ms) { const t = setTimeout(fn, ms); if (t && t.unref) t.unref(); timers.push(t); return t; },
        clearTimeout: function (t) { clearTimeout(t); },
        setInterval: function (fn, ms) { const t = setInterval(fn, ms); if (t && t.unref) t.unref(); timers.push(t); return t; },
        clearInterval: function (t) { clearInterval(t); },
      };
      sandbox.globalThis = sandbox;
      vm.createContext(sandbox);
      vm.runInContext(validitySource, sandbox, { filename: "jobs-validity.js" });
      vm.runInContext(rnSource, sandbox, { filename: "remote-rn.js" });
      return {
        els: els, docListeners: docListeners, winListeners: winListeners, fetchCalls: fetchCalls,
        root: root, document: document, sandbox: sandbox,
        advance: function (ms) { offset += ms; },
        flush: flush,
        fireWin: function (t, ev) { (winListeners[t] || []).slice().forEach(function (fn) { fn.call(root, ev || {}); }); },
        fireDoc: function (t, ev) { (docListeners[t] || []).slice().forEach(function (fn) { fn.call(document, ev || {}); }); },
      };
    }
    return { loadRn: loadRn, liveJob: liveJob, livePayload: livePayload, makeEl: makeEl };
  })();

  // ---- R07 focus -> visibilitychange must not abort the fresh revalidation ---
  {
    const h = RN_DOM.loadRn();
    const job = RN_DOM.liveJob();
    const payload = RN_DOM.livePayload(job);
    const okBoot = h.fetchCalls.length === 1;
    // While the initial payload is in flight the filter toggle is disabled and
    // clicking it is ignored.
    const busyDisabled = h.els.toggle.disabled === true;
    h.els.toggle.dispatch("click");
    const guarded = h.els.toggle.getAttribute("aria-expanded") === "false";
    h.fetchCalls[0].resolve({ status: 200, ok: true, json: function () { return Promise.resolve(payload); } });
    await h.flush(10);
    const ready = h.els.toggle.disabled === false && h.els.list.children.length >= 1;
    h.els.toggle.dispatch("click");
    const opened = h.els.toggle.getAttribute("aria-expanded") === "true";
    // More than 8s later focus triggers a background revalidation fetch.
    h.advance(9000);
    h.fireWin("focus");
    const focusFetch = h.fetchCalls.length === 2 ? h.fetchCalls[1] : null;
    const focusInFlight = !!focusFetch && !!focusFetch.signal && focusFetch.signal.aborted === false;
    // visibilitychange fires right after focus: the dedupe gate must skip
    // without aborting the request focus just started.
    h.document.visibilityState = "visible";
    h.fireDoc("visibilitychange");
    const afterVis = {
      calls: h.fetchCalls.length,
      stillNotAborted: !!focusFetch && focusFetch.signal.aborted === false,
      focusControllerLive: focusFetch && focusFetch.signal && focusFetch.signal.reason !== "aborted",
    };
    const ok = okBoot && busyDisabled && guarded && ready && opened &&
      focusInFlight && afterVis.calls === 2 && afterVis.stillNotAborted && afterVis.focusControllerLive;
    add("R07", "focus_then_visibilitychange_keeps_revalidation_inflight_and_toggle_busy", ok,
      JSON.stringify({ okBoot, busyDisabled, guarded, ready, opened, focusInFlight, afterVis }));
    // Resolve the pending request so timers/promises settle.
    if (focusFetch) {
      focusFetch.resolve({ status: 200, ok: true, json: function () { return Promise.resolve(payload); } });
      await h.flush(10);
    }
  }

  // ---- R08 live detail links carry rn-job-link rn-job-detail-link ------------
  {
    const h = RN_DOM.loadRn();
    const job = RN_DOM.liveJob();
    h.fetchCalls[0].resolve({ status: 200, ok: true, json: function () { return Promise.resolve(RN_DOM.livePayload(job)); } });
    await h.flush(10);
    const anchors = [];
    const walk = function (node) {
      (node.children || []).forEach(function (c) {
        if (c && c.nodeType === 1) {
          if (c.tagName === "A") anchors.push(c);
          walk(c);
        }
      });
    };
    walk(h.els.list);
    const detailLinks = anchors.filter(function (a) {
      const cls = " " + (a.className || "") + " ";
      return cls.indexOf(" rn-job-link ") !== -1 && cls.indexOf(" rn-job-detail-link ") !== -1;
    });
    const ok = detailLinks.length >= 1 &&
      detailLinks[0].getAttribute("href") === "/jobs/remote-rn/job/acme--1/" &&
      detailLinks[0].textContent === "View job details";
    add("R08", "live_client_detail_link_has_ssr_parity_classes", ok,
      JSON.stringify({ count: detailLinks.length, href: detailLinks[0] && detailLinks[0].getAttribute("href"), cls: detailLinks[0] && detailLinks[0].className }));
  }

  // ---- R09 sample mode never renders a /job/.. detail link ------------------
  {
    const job = RN_DOM.liveJob();
    const h = RN_DOM.loadRn({ mode: "sample", embeddedJobs: [job] });
    await h.flush(10);
    const anchors = [];
    const walk = function (node) {
      (node.children || []).forEach(function (c) {
        if (c && c.nodeType === 1) {
          if (c.tagName === "A") anchors.push(c);
          walk(c);
        }
      });
    };
    walk(h.els.list);
    const bad = anchors.filter(function (a) {
      const href = a.getAttribute("href") || "";
      return href.indexOf("/jobs/remote-rn/job/") !== -1 || (" " + (a.className || "") + " ").indexOf(" rn-job-detail-link ") !== -1;
    });
    const cardsRendered = h.els.list.children.length >= 1;
    add("R09", "sample_mode_renders_no_detail_links", cardsRendered && bad.length === 0 && h.fetchCalls.length === 0,
      JSON.stringify({ cards: h.els.list.children.length, bad: bad.length, fetches: h.fetchCalls.length }));
  }

  // ---- R10 CSS: homepage detail link rule targets the real .job-row card ----
  {
    const css = fs.readFileSync(path.join(ROOT, "site", "static", "site.css"), "utf8");
    const ok = css.indexOf(".job-card") === -1 &&
      css.indexOf(".job-row .job-detail-links") !== -1 &&
      css.indexOf(".job-row .job-detail-link") !== -1;
    add("R10", "home_detail_link_css_targets_job_row_not_dead_job_card", ok, "");
  }

  // ---- R11 R3: card footer has 2 actions (View details + Compare) + license hint ----
  {
    const h = RN_DOM.loadRn();
    const job = RN_DOM.liveJob();
    h.fetchCalls[0].resolve({ status: 200, ok: true, json: function () { return Promise.resolve(RN_DOM.livePayload(job)); } });
    await h.flush(10);
    const findAllByClass = function (root, clsName) {
      const out = [];
      const walk = function (node) {
        (node && node.children || []).forEach(function (c) {
          if (c && c.nodeType === 1) {
            if ((" " + (c.className || "") + " ").indexOf(" " + clsName + " ") !== -1) out.push(c);
            walk(c);
          }
        });
      };
      walk(root);
      return out;
    };
    const footBars = findAllByClass(h.els.list, "rn-job-foot-actions");
    const footTexts = footBars.length ? footBars[0].children.map((c) => c.textContent) : [];
    const hints = findAllByClass(h.els.fields, "rn-license-hint");
    const ok = footBars.length === 1 &&
      footTexts.length === 2 &&
      footTexts[0] === "View details" &&
      footTexts[1] === "Compare" &&
      hints.length === 1 &&
      hints[0].textContent.indexOf("Compact accepted") !== -1 &&
      hints[0].textContent.indexOf("Compact required") !== -1;
    add("R11", "r3_card_footer_two_buttons_and_license_micro_hint", ok,
      JSON.stringify({ footTexts: footTexts, hintCount: hints.length }));
  }

  // ---- R12 P2-06 compare panel focus moves to heading and returns to opener --
  {
    const mkJob = function (sid) {
      const j = RN_DOM.liveJob();
      j.source_job_id = sid;
      j.title = "Utilization Review Nurse " + sid;
      j.canonical_url = "https://jobs.acme.example/" + sid + "/x/";
      j.apply_url = "https://jobs.acme.example/" + sid + "/apply";
      return j;
    };
    const jobs = [mkJob("101"), mkJob("202"), mkJob("303")];
    const h = RN_DOM.loadRn();
    const payload = { generated_at: new Date().toISOString(), valid_until: new Date(Date.now() + 24 * 3600 * 1000).toISOString(), status: "ok", total: 3, employer_count: 1, jobs: jobs };
    h.fetchCalls[0].resolve({ status: 200, ok: true, json: function () { return Promise.resolve(payload); } });
    await h.flush(10);
    const cmpBtns = h.els.list.querySelectorAll("[data-job-compare]");
    const clickOn = function (host, target) { host.dispatch("click", { target: target, preventDefault: function () {} }); };
    clickOn(h.els.list, cmpBtns[0]);
    clickOn(h.els.list, cmpBtns[1]);
    const bar = h.els.compareBar;
    const panel = h.els.comparePanel;
    const btn1 = bar.querySelector("[data-compare-open]");
    const barReady = !bar.hidden && !!btn1 && btn1.getAttribute("aria-expanded") === "false";
    // Open: panel visible, focus lands on the heading (tabindex=-1), aria-expanded flips.
    clickOn(bar, btn1);
    const heading = panel.querySelector("[data-compare-heading]");
    const openBtn = bar.querySelector("[data-compare-open]");
    const openedOk = barReady && panel.hidden === false && !!heading &&
      heading.getAttribute("tabindex") === "-1" &&
      heading.textContent === "Side-by-side comparison" &&
      h.document.activeElement === heading &&
      !!openBtn && openBtn.getAttribute("aria-expanded") === "true" &&
      panel.querySelectorAll("[data-compare-remove]").length === 2;
    // Escape closes the panel and returns focus to the opener button.
    h.fireDoc("keydown", { key: "Escape" });
    const escBtn = bar.querySelector("[data-compare-open]");
    const escOk = panel.hidden === true && !!escBtn && h.document.activeElement === escBtn &&
      escBtn.getAttribute("aria-expanded") === "false";
    // Reopen, then toggle closed by clicking the opener: focus returns to it.
    clickOn(bar, escBtn);
    const reopenOk = panel.hidden === false && h.document.activeElement === panel.querySelector("[data-compare-heading]");
    const closeBtn = bar.querySelector("[data-compare-open]");
    clickOn(bar, closeBtn);
    const toggledBtn = bar.querySelector("[data-compare-open]");
    const closeOk = panel.hidden === true && !!toggledBtn && h.document.activeElement === toggledBtn;
    add("R12", "p206_compare_panel_focus_heading_and_return_to_opener", openedOk && escOk && reopenOk && closeOk,
      JSON.stringify({ barReady, openedOk, escOk, reopenOk, closeOk, active: h.document.activeElement && h.document.activeElement.className }));
  }

  // ---- R13 P2-06 removing a column moves focus to the adjacent remove button --
  {
    const mkJob = function (sid) {
      const j = RN_DOM.liveJob();
      j.source_job_id = sid;
      j.title = "Utilization Review Nurse " + sid;
      j.canonical_url = "https://jobs.acme.example/" + sid + "/x/";
      j.apply_url = "https://jobs.acme.example/" + sid + "/apply";
      return j;
    };
    const jobs = [mkJob("101"), mkJob("202"), mkJob("303")];
    const h = RN_DOM.loadRn();
    const payload = { generated_at: new Date().toISOString(), valid_until: new Date(Date.now() + 24 * 3600 * 1000).toISOString(), status: "ok", total: 3, employer_count: 1, jobs: jobs };
    h.fetchCalls[0].resolve({ status: 200, ok: true, json: function () { return Promise.resolve(payload); } });
    await h.flush(10);
    const cmpBtns = h.els.list.querySelectorAll("[data-job-compare]");
    const clickOn = function (host, target) { host.dispatch("click", { target: target, preventDefault: function () {} }); };
    clickOn(h.els.list, cmpBtns[0]);
    clickOn(h.els.list, cmpBtns[1]);
    clickOn(h.els.list, cmpBtns[2]);
    const bar = h.els.compareBar;
    const panel = h.els.comparePanel;
    clickOn(bar, bar.querySelector("[data-compare-open]"));
    const removes = panel.querySelectorAll("[data-compare-remove]");
    const firstId = removes[0] && removes[0].getAttribute("data-compare-remove");
    if (removes[0]) removes[0].focus();
    clickOn(panel, removes[0]);
    const after = panel.querySelectorAll("[data-compare-remove]");
    const active = h.document.activeElement;
    const ok = removes.length === 3 && after.length === 2 && panel.hidden === false &&
      !!active && active !== removes[0] &&
      active.getAttribute && active.getAttribute("data-compare-remove") !== null &&
      active.getAttribute("data-compare-remove") !== firstId &&
      after.indexOf(active) !== -1;
    add("R13", "p206_compare_panel_remove_focuses_adjacent_remove_button", ok,
      JSON.stringify({ before: removes.length, after: after.length, active: active && active.getAttribute && active.getAttribute("data-compare-remove"), hidden: panel.hidden }));
  }

  // ---- R14 P2-06 desktop compare bar docks to the viewport bottom ----------
  {
    const css = fs.readFileSync(path.join(ROOT, "site", "static", "site.css"), "utf8");
    const desktopIdx = css.indexOf("@media (min-width: 769px)");
    const mobileIdx = css.indexOf("@media (max-width: 768px)");
    const slice = desktopIdx !== -1 ? css.slice(desktopIdx, mobileIdx > desktopIdx ? mobileIdx : undefined) : "";
    const ok = desktopIdx !== -1 && mobileIdx !== -1 && desktopIdx < mobileIdx &&
      slice.indexOf(".jobs-compare-bar:not([hidden])") !== -1 &&
      slice.indexOf("position: fixed;") !== -1 &&
      slice.indexOf("bottom: 0;") !== -1 &&
      slice.indexOf(".jobs-browser.has-compare-bar") !== -1 &&
      slice.indexOf("padding-bottom:") !== -1 &&
      css.indexOf("body:has(.jobs-browser.has-compare-bar)") !== -1 &&
      css.indexOf(".jobs-compare-heading") !== -1 &&
      css.indexOf(".jobs-compare-heading:focus-visible") !== -1;
    add("R14", "p206_desktop_compare_bar_fixed_dock_and_footer_padding", ok,
      JSON.stringify({ desktopIdx, mobileIdx, sliceLen: slice.length }));
  }
}

main().then(function () {
  const failed = results.filter((r) => !r.pass);
  const out = { total: results.length, passed: results.length - failed.length, failed: failed.length, results: results };
  console.log(JSON.stringify(out, null, 2));
  process.exit(failed.length ? 1 : 0);
}).catch(function (err) {
  console.error("HARNESS ERROR", err && err.stack ? err.stack : err);
  process.exit(2);
});
