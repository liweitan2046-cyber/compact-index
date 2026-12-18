/* M3 Node harness: contextual jobs entry in checker.js and the M3 pure helpers
 * in remote-rn.js (expanded-view persistence sanitising, license state names).
 * No external dependencies. Outputs JSON summary on the last line; exits 1 on
 * any failed check. */
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ROOT = path.resolve(__dirname, "..");
const CHECKER_PATH = path.join(ROOT, "site", "static", "checker.js");
const RN_PATH = path.join(ROOT, "site", "static", "jobs", "remote-rn.js");
const DATA_PATH = path.join(ROOT, "site", "dist", "assets", "data", "checker.json");

const results = [];
function add(id, name, pass, detail) {
  results.push({ id, name, pass: !!pass, detail: detail === undefined ? "" : String(detail) });
}
function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }

const checkerSource = fs.readFileSync(CHECKER_PATH, "utf8");
const rnSource = fs.readFileSync(RN_PATH, "utf8");
const rn = require(RN_PATH);
const data = JSON.parse(fs.readFileSync(DATA_PATH, "utf8"));

// ---- checker.js VM loader with hook injected before the closing IIFE -------
const HOOK = `
globalThis.__M3_TEST__ = {
  canShowJobsContext: canShowJobsContext,
  jobsContextMarkup: jobsContextMarkup,
  jobsPayloadTrusted: jobsPayloadTrusted,
  jobsAvailable: jobsAvailable,
  attachJobsContext: attachJobsContext,
  readJobsConfig: readJobsConfig,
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
    getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; }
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
      addEventListener: noop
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
// Find stable sample pairs from the real data instead of assuming a status.
const nlcYes = (() => {
  for (const h of data.states) for (const t of data.states) {
    if (h.code === t.code) continue;
    const rec = lookup("nlc", h.code), tar = lookup("nlc", t.code);
    if (rec && tar && rec.status === "active" && tar.status === "active") {
      return { compact: compacts.nlc, home: rec, target: tar };
    }
  }
  return null;
})();
const nlcNo = (() => {
  for (const h of data.states) for (const t of data.states) {
    if (h.code === t.code) continue;
    const rec = lookup("nlc", h.code), tar = lookup("nlc", t.code);
    if (rec && tar && rec.status === "active" && tar.status === "not_member") {
      return { compact: compacts.nlc, home: rec, target: tar };
    }
  }
  return null;
})();
const nlcSame = (() => {
  const rec = lookup("nlc", "TX");
  return { compact: compacts.nlc, home: rec, target: rec };
})();
const psypactYes = (() => {
  for (const t of data.states) {
    const rec = lookup("psypact", "TX"), tar = lookup("psypact", t.code);
    if (rec && tar && tar.code !== rec.code && rec.status === "active" && tar.status === "active") {
      return { compact: compacts.psypact, home: rec, target: tar };
    }
  }
  return null;
})();

const SAMPLE_CFG = { mode: "sample", page: "/jobs/remote-rn/", sampleDate: "2026-12-18", sampleDateText: "December 18, 2026" };
const LIVE_CFG = { mode: "live", page: "/jobs/remote-rn/", api: "/api/jobs/remote-rn", timeoutMs: 10000 };

function hasJobsEntry(html) { return /class="result-jobs"/.test(html); }

async function main() {
  if (!nlcYes || !nlcNo || !psypactYes) {
    add("C00", "fixture_pairs_available", false, "missing nlc/psypact fixture pairs");
    return;
  }

  // ---- C01 eligibility gate ------------------------------------------------
  {
    const T = loadChecker({ config: SAMPLE_CFG });
    const yes = T.buildResult(nlcYes.compact, nlcYes.home, nlcYes.target);
    const no = T.buildResult(nlcNo.compact, nlcNo.home, nlcNo.target);
    const same = T.buildResult(nlcSame.compact, nlcSame.home, nlcSame.target);
    const psy = T.buildResult(psypactYes.compact, psypactYes.home, psypactYes.target);
    const checks = [
      yes.type === "yes",
      T.canShowJobsContext(yes, nlcYes.compact, SAMPLE_CFG) === true,
      T.canShowJobsContext(yes, nlcYes.compact, LIVE_CFG) === true,
      T.canShowJobsContext(no, nlcNo.compact, SAMPLE_CFG) === false,
      T.canShowJobsContext(same, nlcSame.compact, SAMPLE_CFG) === false,
      T.canShowJobsContext(psy, psypactYes.compact, SAMPLE_CFG) === false,
      T.canShowJobsContext(yes, nlcYes.compact, { mode: "off", page: "/jobs/remote-rn/" }) === false,
      T.canShowJobsContext(yes, nlcYes.compact, null) === false,
      T.canShowJobsContext(null, nlcYes.compact, SAMPLE_CFG) === false
    ];
    add("C01", "eligibility_only_nlc_yes_with_sample_or_live_mode", checks.every(Boolean), JSON.stringify({ yes: yes.type, no: no.type, same: same.type, psy: psy.type }));
  }

  // ---- C02 sample markup ---------------------------------------------------
  {
    const T = loadChecker({ config: SAMPLE_CFG });
    const yes = T.buildResult(nlcYes.compact, nlcYes.home, nlcYes.target);
    const html = T.jobsContextMarkup(SAMPLE_CFG, yes, nlcYes.compact, nlcYes.home, nlcYes.target);
    const lower = html.toLowerCase();
    const ok = html.indexOf("RN Job Examples") !== -1 &&
      html.indexOf("Historical research examples") !== -1 &&
      html.indexOf("not live openings") !== -1 &&
      html.indexOf("Examples checked December 18, 2026") !== -1 &&
      html.indexOf("href='/jobs/remote-rn/'") !== -1 &&
      html.indexOf('class="result-jobs"') !== -1 &&
      html.indexOf('data-jobs-context="sample"') !== -1 &&
      html.indexOf("not an employer hiring decision") !== -1 &&
      lower.indexOf("you qualify") === -1 &&
      lower.indexOf("you can legally") === -1 &&
      lower.indexOf("these jobs are available to you") === -1 &&
      !/<a href="/.test(html);
    add("C02", "sample_markup_clear_historical_example_single_quoted_link", ok, html.slice(0, 160));
  }

  // ---- C03 live markup -----------------------------------------------------
  {
    const T = loadChecker({ config: LIVE_CFG });
    const yes = T.buildResult(nlcYes.compact, nlcYes.home, nlcYes.target);
    const html = T.jobsContextMarkup(LIVE_CFG, yes, nlcYes.compact, nlcYes.home, nlcYes.target);
    const lower = html.toLowerCase();
    const ok = html.indexOf("Compare remote RN job requirements") !== -1 &&
      html.indexOf("Check how employers describe license requirements, residency restrictions and schedules.") !== -1 &&
      html.indexOf("href='/jobs/remote-rn/'") !== -1 &&
      html.indexOf('data-jobs-context="live"') !== -1 &&
      html.indexOf("Historical research") === -1 &&
      lower.indexOf("you qualify") === -1 &&
      lower.indexOf("you can legally") === -1 &&
      lower.indexOf("these jobs are available to you") === -1;
    add("C03", "live_markup_required_copy_no_qualification_promises", ok, html.slice(0, 160));
  }

  // ---- C04 sample renderResult appends entry, preserves anchor contract ----
  {
    const T = loadChecker({ config: SAMPLE_CFG });
    const yes = T.buildResult(nlcYes.compact, nlcYes.home, nlcYes.target);
    const box = makeContainer();
    T.renderResult(box, yes, nlcYes.compact, nlcYes.home, nlcYes.target);
    const doubleAnchors = (box.innerHTML.match(/<a href="/g) || []).length;
    const uniqueHrefs = Object.keys(yes.links.reduce((acc, l) => { acc[l.href] = 1; return acc; }, {})).length;
    const ok = hasJobsEntry(box.innerHTML) &&
      box.getAttribute("data-jobs-context") === "sample" &&
      box.innerHTML.indexOf("Compare example RN job requirements") !== -1 &&
      doubleAnchors === uniqueHrefs;
    add("C04", "sample_result_renders_context_entry_and_keeps_result_anchor_contract", ok, `anchors=${doubleAnchors} unique=${uniqueHrefs}`);
  }

  // ---- C05/C06/C07 no entry for non-nlc, same state, no path ---------------
  {
    const T = loadChecker({ config: SAMPLE_CFG });
    const psy = T.buildResult(psypactYes.compact, psypactYes.home, psypactYes.target);
    const b1 = makeContainer();
    T.renderResult(b1, psy, psypactYes.compact, psypactYes.home, psypactYes.target);
    add("C05", "non_nlc_yes_result_has_no_jobs_entry", !hasJobsEntry(b1.innerHTML) && b1.getAttribute("data-jobs-context") === "", b1.getAttribute("data-jobs-context"));

    const same = T.buildResult(nlcSame.compact, nlcSame.home, nlcSame.target);
    const b2 = makeContainer();
    T.renderResult(b2, same, nlcSame.compact, nlcSame.home, nlcSame.target);
    add("C06", "same_state_result_has_no_jobs_entry", !hasJobsEntry(b2.innerHTML) && b2.getAttribute("data-jobs-context") === "", b2.getAttribute("data-jobs-context"));

    const no = T.buildResult(nlcNo.compact, nlcNo.home, nlcNo.target);
    const b3 = makeContainer();
    T.renderResult(b3, no, nlcNo.compact, nlcNo.home, nlcNo.target);
    add("C07", "no_pathway_result_has_no_jobs_entry", !hasJobsEntry(b3.innerHTML) && b3.getAttribute("data-jobs-context") === "", b3.getAttribute("data-jobs-context"));
  }

  // ---- C08 off config: readJobsConfig is null, nothing rendered ------------
  {
    const T = loadChecker({ config: { mode: "off", page: "/jobs/remote-rn/" } });
    const yes = T.buildResult(nlcYes.compact, nlcYes.home, nlcYes.target);
    const box = makeContainer();
    T.renderResult(box, yes, nlcYes.compact, nlcYes.home, nlcYes.target);
    add("C08", "off_mode_config_is_ignored_and_renders_no_entry", T.readJobsConfig() === null && !hasJobsEntry(box.innerHTML), String(T.readJobsConfig()));
  }

  // ---- C09 live fetch success shows entry ----------------------------------
  {
    let requested = null;
    const fetchOk = function (url, init) {
      requested = { url: url, init: init };
      return Promise.resolve({ ok: true, status: 200, json: function () { return Promise.resolve({ status: "ok", jobs: [] }); } });
    };
    const T = loadChecker({ config: LIVE_CFG, fetch: fetchOk });
    const yes = T.buildResult(nlcYes.compact, nlcYes.home, nlcYes.target);
    const box = makeContainer();
    T.renderResult(box, yes, nlcYes.compact, nlcYes.home, nlcYes.target);
    const pendingAttr = box.getAttribute("data-jobs-context");
    await sleep(10);
    const ok = pendingAttr === "pending" && box.getAttribute("data-jobs-context") === "live" &&
      hasJobsEntry(box.innerHTML) && box.innerHTML.indexOf("Compare remote RN job requirements") !== -1 &&
      requested && requested.url === "/api/jobs/remote-rn" && requested.init && requested.init.cache === "no-store" &&
      requested.init.credentials === "omit";
    add("C09", "live_available_feed_shows_context_entry_after_trusted_response", ok, `pending=${pendingAttr} final=${box.getAttribute("data-jobs-context")}`);
  }

  // ---- C10/C11 live failure or degraded hides entry ------------------------
  {
    const fetchFail = function () { return Promise.resolve({ ok: false, status: 503, json: function () { return Promise.resolve({}); } }); };
    const T = loadChecker({ config: LIVE_CFG, fetch: fetchFail });
    const yes = T.buildResult(nlcYes.compact, nlcYes.home, nlcYes.target);
    const box = makeContainer();
    T.renderResult(box, yes, nlcYes.compact, nlcYes.home, nlcYes.target);
    await sleep(10);
    add("C10", "live_feed_failure_hides_context_entry_without_affecting_result", !hasJobsEntry(box.innerHTML) && box.getAttribute("data-jobs-context") === "unavailable" && box.innerHTML.indexOf("result-verdict") !== -1, box.getAttribute("data-jobs-context"));

    const fetchDegraded = function () { return Promise.resolve({ ok: true, status: 200, json: function () { return Promise.resolve({ status: "degraded", jobs: [] }); } }); };
    const T2 = loadChecker({ config: LIVE_CFG, fetch: fetchDegraded });
    const box2 = makeContainer();
    T2.renderResult(box2, yes, nlcYes.compact, nlcYes.home, nlcYes.target);
    await sleep(10);
    add("C11", "live_degraded_payload_is_not_trusted", !hasJobsEntry(box2.innerHTML) && box2.getAttribute("data-jobs-context") === "unavailable", box2.getAttribute("data-jobs-context"));
  }

  // ---- C12 stale async response cannot attach to a newer result -----------
  {
    let release = null;
    const deferredFetch = function () {
      return new Promise(function (resolve) {
        release = function () { resolve({ ok: true, status: 200, json: function () { return Promise.resolve({ status: "ok", jobs: [] }); } }); };
      });
    };
    const T = loadChecker({ config: LIVE_CFG, fetch: deferredFetch });
    const yes = T.buildResult(nlcYes.compact, nlcYes.home, nlcYes.target);
    const no = T.buildResult(nlcNo.compact, nlcNo.home, nlcNo.target);
    const box = makeContainer();
    T.renderResult(box, yes, nlcYes.compact, nlcYes.home, nlcYes.target);
    // user switches to a different result before the feed answers
    T.renderResult(box, no, nlcNo.compact, nlcNo.home, nlcNo.target);
    if (release) release();
    await sleep(10);
    const ok = !hasJobsEntry(box.innerHTML) && box.getAttribute("data-result-type") === "no" && box.getAttribute("data-jobs-context") === "";
    add("C12", "stale_live_response_cannot_attach_after_result_changes", ok, `type=${box.getAttribute("data-result-type")} ctx=${box.getAttribute("data-jobs-context")}`);
  }

  // ---- C13 live timeout clears pending and attaches nothing ----------------
  {
    const hangingFetch = function () { return new Promise(function () {}); };
    const cfg = Object.assign({}, LIVE_CFG, { timeoutMs: 25 });
    const T = loadChecker({ config: cfg, fetch: hangingFetch });
    const yes = T.buildResult(nlcYes.compact, nlcYes.home, nlcYes.target);
    const box = makeContainer();
    T.renderResult(box, yes, nlcYes.compact, nlcYes.home, nlcYes.target);
    await sleep(70);
    const ok = box.getAttribute("data-jobs-context") === "unavailable" && !hasJobsEntry(box.innerHTML) && box.innerHTML.indexOf("result-verdict") !== -1;
    add("C13", "live_timeout_hides_entry_and_keeps_policy_result", ok, box.getAttribute("data-jobs-context"));
  }

  // ---- C14 checker.js source contract for reset / history recovery ---------
  {
    const src = checkerSource;
    const lower = src.toLowerCase();
    const tokens = ["data-checker-reset", "data-checker-jobs", "result-jobs", "Compare example RN job requirements", "Compare remote RN job requirements",
      "resetForm", "applyLocation", "popstate", "pageshow", "data-jobs-context"];
    const missing = tokens.filter((t) => src.indexOf(t) === -1);
    const banned = ["You qualify for these jobs", "You can legally work in this state", "These jobs are available to you"];
    const leaked = banned.filter((b) => lower.indexOf(b.toLowerCase()) !== -1);
    add("C14", "checker_js_reset_history_and_copy_contract", missing.length === 0 && leaked.length === 0, `missing=${missing.join(",")} leaked=${leaked.join(",")}`);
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
    const ids = rn.cleanExpandedIds(["rn-detail-acme-1", "rn-detail-expired-9", 42, "rn-detail-acme-1"], validJobs);
    const ok = JSON.stringify(ids) === JSON.stringify(["rn-detail-acme-1"]) && rn.domIdFor({ employer_id: "acme", source_job_id: "1" }) === "rn-detail-acme-1";
    add("R03", "expanded_ids_filtered_to_currently_valid_jobs", ok, JSON.stringify(ids));
  }

  // ---- R04 remote-rn.js source contract for reverse links + persistence -----
  {
    const src = rnSource;
    const lower = src.toLowerCase();
    const needles = ["/method/#jobs-data", "How listings are checked", "licenseStatesFor", "buildStoredView", "sanitizeStoredView",
      "cleanExpandedIds", "applyStoredExpanded", "compact-rn-jobs-view"];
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
