/* Production checker.js regression harness.
 *
 * Loads the shipped checker.js (not a reimplementation), injects a read-only
 * test hook before the closing IIFE, and runs the full 6 x 51 x 51 matrix
 * against the generated checker.json.
 *
 * M4 strengthening (supersedes the M3 quoting workaround):
 *   - All anchors are parsed structurally (single quotes, double quotes,
 *     unquoted values, any attribute order). No string-pattern counting of
 *     `href="` remains.
 *   - Policy anchors are verified separately from the contextual jobs entry:
 *     order, href, label and count must match result.links exactly; the jobs
 *     entry is checked per profession / state pair / mode / API state.
 *   - Policy results are compared case-by-case against a frozen M0 baseline
 *     (tools/baseline/checker-m0-policy-baseline.tsv, archived 2026-12-17
 *     matrix at commit ddcfc3a), independent of the candidate build.
 *   - The matrix is rendered in off mode, sample mode and live mode under
 *     sixteen mocked API states (valid, empty, all-expired, empty objects,
 *     missing fields, degraded, unavailable, unknown status, bad timestamps,
 *     future verification, HTTP 503, bad apply link, partial valid, bad total,
 *     empty-with-jobs).
 *
 * Usage: node tools/checker_regression.js <checker.js> <checker.json> <out.json> [current|baseline] [baseline.tsv]
 */
"use strict";

const fs = require("fs");
const path = require("path");
const vm = require("vm");
const crypto = require("crypto");

const jsPath = process.argv[2];
const dataPath = process.argv[3];
const outPath = process.argv[4];
const mode = process.argv[5] || "current";
const baselinePath = process.argv[6] || path.join(__dirname, "baseline", "checker-m0-policy-baseline.tsv");

if (!jsPath || !dataPath || !outPath) {
  console.error("Usage: node tools/checker_regression.js <checker.js> <checker.json> <out.json> [current|baseline] [baseline.tsv]");
  process.exit(2);
}

const source = fs.readFileSync(jsPath, "utf8");
const data = JSON.parse(fs.readFileSync(dataPath, "utf8"));
const validityCore = require(path.join(__dirname, "..", "site", "static", "jobs", "jobs-validity.js"));

const hook = `
globalThis.__CHECKER_TEST__ = {
  buildResult: buildResult,
  renderResult: renderResult,
  dedupeLinks: typeof dedupeLinks === "function" ? dedupeLinks : null,
  ELIGIBILITY_NOTE: typeof ELIGIBILITY_NOTE !== "undefined" ? ELIGIBILITY_NOTE : null,
  isNoEndorsementRoute: typeof isNoEndorsementRoute === "function" ? isNoEndorsementRoute : null,
  resetJobsProbeCache: typeof resetJobsProbeCache === "function" ? resetJobsProbeCache : null,
  nextStepPlaybookHtml: typeof nextStepPlaybookHtml === "function" ? nextStepPlaybookHtml : null
};
`;
const marker = "})();";
const idx = source.lastIndexOf(marker);
if (idx === -1) {
  console.error("Cannot find closing IIFE marker in checker.js");
  process.exit(2);
}
const instrumented = source.slice(0, idx) + hook + "\n" + source.slice(idx);

// ---- sandbox with switchable jobs config + fetch state ---------------------
let activeConfig = null;
let fetchMode = { kind: "reject" };
const noop = function () {};
const sandbox = {
  console: console,
  URLSearchParams: URLSearchParams,
  Promise: Promise,
  setTimeout: setTimeout,
  clearTimeout: clearTimeout,
  document: {
    readyState: "complete",
    documentElement: { setAttribute: noop },
    addEventListener: noop,
    querySelectorAll: function () { return []; },
    querySelector: function (sel) {
      if (sel === "[data-checker-jobs]" && activeConfig) return { textContent: JSON.stringify(activeConfig) };
      return null;
    }
  },
  window: {
    location: { search: "", pathname: "/tools/checker/", href: "" },
    history: { replaceState: noop, pushState: noop },
    addEventListener: noop,
    CompactJobsValidity: validityCore
  },
  fetch: function () {
    if (fetchMode.kind === "ok") {
      const p = fetchMode.payload;
      return Promise.resolve({ status: 200, ok: true, json: function () { return Promise.resolve(p); } });
    }
    if (fetchMode.kind === "http503") {
      return Promise.resolve({ status: 503, ok: false, json: function () { return Promise.resolve({ status: "unavailable", jobs: [] }); } });
    }
    return Promise.reject(new Error("offline test harness"));
  }
};
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
vm.runInContext(instrumented, sandbox, { filename: jsPath });

const T = sandbox.__CHECKER_TEST__;
if (!T || typeof T.buildResult !== "function") {
  console.error("buildResult was not exposed by checker.js");
  process.exit(2);
}

const compacts = data.compacts;
const states = data.states;
const stateByCode = {};
states.forEach(function (s) { stateByCode[s.code] = s; });
const recordIndex = {};
data.records.forEach(function (r) { recordIndex[r.compact_slug + "|" + r.state_code] = r; });

function lookup(slug, code) {
  const base = recordIndex[slug + "|" + code];
  const st = stateByCode[code];
  if (!base || !st) return null;
  return {
    code: base.state_code,
    name: base.state_name,
    state_slug: base.state_slug,
    status: base.status,
    special_role: base.special_role,
    note: base.note,
    route_type: base.route_type || null,
    entry_type: base.entry_type || null,
    entry_label: base.entry_label || null,
    entry_note: base.entry_note || null,
    endorsement_note: base.endorsement_note || null,
    board_name: base.board_name || null,
    board_url: base.board_url || null,
    endorsement_url: base.endorsement_url || null
  };
}

function makeContainer() {
  return {
    attrs: {},
    innerHTML: "",
    hidden: false,
    setAttribute: function (k, v) { this.attrs[k] = String(v); },
    getAttribute: function (k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; },
    removeAttribute: function (k) { delete this.attrs[k]; },
    // Wave 2: checker.js appends the contextual jobs entry with
    // insertAdjacentHTML("beforeend", ...) instead of innerHTML +=.
    insertAdjacentHTML: function (pos, html) {
      if (pos === "beforeend") this.innerHTML = String(this.innerHTML || "") + String(html);
      else if (pos === "afterbegin") this.innerHTML = String(html) + String(this.innerHTML || "");
      else this.innerHTML = String(html);
    }
  };
}

const failures = [];
function fail(code, detail) {
  if (failures.length < 60) failures.push({ code: code, detail: detail });
  failureCounts[code] = (failureCounts[code] || 0) + 1;
}
const failureCounts = {};

function checkString(value, where) {
  if (typeof value !== "string" || !value.trim()) {
    fail("empty_text", where);
    return false;
  }
  if (/undefined|null/.test(value)) {
    fail("undefined_or_null_text", where + " :: " + value);
    return false;
  }
  return true;
}

// ---- structural HTML anchor parser (quote- and order-agnostic) ------------
function decodeEntities(s) {
  return String(s)
    .replace(/&rarr;/g, "\u2192")
    .replace(/&amp;/g, "&")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'");
}

function parseAttrs(attrText) {
  const attrs = {};
  const order = [];
  const attrRe = /([^\s"'<>\/=]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?/g;
  let a;
  while ((a = attrRe.exec(attrText))) {
    const name = a[1].toLowerCase();
    const value = a[2] !== undefined ? a[2] : (a[3] !== undefined ? a[3] : (a[4] !== undefined ? a[4] : null));
    attrs[name] = value;
    order.push(name);
  }
  return { attrs: attrs, order: order };
}

function parseAnchors(html) {
  const anchors = [];
  const re = /<a\b([^>]*)>([\s\S]*?)<\/a\s*>/gi;
  let m;
  while ((m = re.exec(html))) {
    const a = parseAttrs(m[1]);
    const text = decodeEntities(m[2].replace(/<[^>]*>/g, "")).trim();
    anchors.push({
      hasHref: Object.prototype.hasOwnProperty.call(a.attrs, "href"),
      href: a.attrs.href,
      text: text,
      attrs: a.attrs,
      attrOrder: a.order
    });
  }
  const openCount = (html.match(/<a\b/gi) || []).length;
  return { anchors: anchors, openCount: openCount };
}

function parseBlocks(html, cls) {
  const re = new RegExp('<div class="' + cls + '"([^>]*)>([\\s\\S]*?)<\\/div>', "g");
  const out = [];
  let m;
  while ((m = re.exec(html))) out.push({ attrs: parseAttrs(m[1]).attrs, inner: m[2] });
  return out;
}

// Expected copy per outcome (mirrors checker.js contract, asserted independently).
const JOB_LABELS = {
  sample: {
    yes: "Compare example RN job requirements",
    no: "See how example employers state license requirements",
    "not-yet": "See how example employers state license requirements"
  },
  live: {
    yes: "Compare remote RN job requirements",
    no: "Check whether employers require a separate state license",
    "not-yet": "Research employer license and schedule requirements"
  }
};
const BANNED_JOBS_COPY = ["you qualify", "you are eligible", "legally authorized", "guaranteed", "these jobs are available", "you can legally work", "you can legally"];

const jobsStats = {
  modes: {},
  live_states: {},
  total_renders: 0,
  entries_total: 0,
  duplicate_entries: 0,
  bad_hrefs: 0,
  empty_hrefs: 0,
  bad_domains: 0,
  label_mismatches: 0,
  copy_violations: 0,
  policy_anchor_mismatches: 0,
  stray_anchors: 0,
  unexpected_entries: 0,
  missing_entries: 0
};

function verifyPolicyAnchors(html, uniqueLinks, where, opts) {
  opts = opts || {};
  const blocks = parseBlocks(html, "result-links");
  if (blocks.length !== 1) {
    jobsStats.policy_anchor_mismatches++;
    fail("result_links_block_count", where + " :: " + blocks.length);
    return;
  }
  const parsed = parseAnchors(blocks[0].inner);
  if (parsed.openCount !== parsed.anchors.length) {
    jobsStats.policy_anchor_mismatches++;
    fail("malformed_policy_anchor", where);
  }
  if (parsed.anchors.length !== uniqueLinks.length) {
    jobsStats.policy_anchor_mismatches++;
    fail("policy_anchor_count_mismatch", where + " :: " + parsed.anchors.length + " vs " + uniqueLinks.length);
    return;
  }
  for (let i = 0; i < uniqueLinks.length; i++) {
    const a = parsed.anchors[i];
    const link = uniqueLinks[i];
    if (!a.hasHref || typeof a.href !== "string" || !a.href.trim()) {
      jobsStats.empty_hrefs++;
      fail("policy_href_empty", where + " :: link#" + i);
    } else if (/^(javascript|data|vbscript):/i.test(a.href) || a.href === "undefined" || a.href === "null") {
      jobsStats.bad_hrefs++;
      fail("policy_href_scheme", where + " :: " + a.href);
    }
    if (a.href !== link.href) {
      jobsStats.policy_anchor_mismatches++;
      fail("policy_href_mismatch", where + " :: #" + i + " " + a.href + " vs " + link.href);
    }
    const wantText = decodeEntities(link.label) + " \u2192";
    if (!opts.light && a.text !== wantText) {
      jobsStats.policy_anchor_mismatches++;
      fail("policy_label_mismatch", where + " :: #" + i + " " + a.text + " vs " + wantText);
    }
  }
}

// V2-NEXT-STEP-GUIDES-CTA: exact positive expectations for the render-only
// next-step card. No /jobs/ link is ever expected here.
function expectedNextStepAnchors(result, compact, home, target) {
  if (!result || (result.type !== "no" && result.type !== "not-yet")) return [];
  if (!compact || !home || !target) return [];
  const noEndorsementTarget = T.isNoEndorsementRoute
    ? !!T.isNoEndorsementRoute(target)
    : target.route_type === "independent_application_no_endorsement";
  const anchors = [];
  let guide = null;
  if (compact.slug === "nlc" && target.code === "CA") {
    guide = { href: "/guides/california-rn-endorsement/", label: "California RN license by endorsement checklist \u2192" };
  } else if (compact.slug === "nlc" && target.code === "NY") {
    guide = { href: "/guides/new-york-rn-endorsement/", label: "New York RN endorsement: Form 1 guide \u2192" };
  } else if (compact.slug === "nlc" && target.code === "IL") {
    guide = { href: "/guides/illinois-rn-license-endorsement/", label: "Illinois RN license endorsement guide \u2192" };
  } else if (compact.slug === "nlc" && target.code === "MA") {
    guide = { href: "/guides/massachusetts-rn-license-endorsement/", label: "Massachusetts RN license endorsement guide \u2192" };
  } else if (compact.slug === "counseling" && target.code === "TX") {
    guide = { href: "/guides/texas-lpc-license-requirements/", label: "Texas LPC license requirements guide \u2192" };
  } else if (compact.slug === "social-work") {
    guide = { href: "/guides/social-work-compact-2027-timeline/", label: "Social Work Compact 2027 timeline and state routes \u2192" };
  }
  // Free official-source guide first; optional $39 workbook is the quiet last line.
  if (guide) anchors.push(guide);
  // Wave 2: the paid Playbook / 25-route tracker CTA is withheld when the
  // target state has no endorsement route (independent_application_no_endorsement).
  if (!noEndorsementTarget) {
    anchors.push({
      href: "/pricing/",
      label: "Compare the $39 State-to-State Playbook & 25-route tracker \u2192"
    });
  }
  return anchors;
}

function verifyNextStep(html, result, compact, home, target, where) {
  const expected = expectedNextStepAnchors(result, compact, home, target);
  const blocks = parseBlocks(html, "result-next-step");
  if (blocks.length !== (expected.length ? 1 : 0)) {
    jobsStats.stray_anchors++;
    fail("next_step_block_count", where + " :: " + blocks.length + " vs " + (expected.length ? 1 : 0));
    return expected.length;
  }
  if (!blocks.length) return 0;
  if (!Object.prototype.hasOwnProperty.call(blocks[0].attrs, "data-checker-next-step")) {
    fail("next_step_attr_missing", where);
  }
  const parsed = parseAnchors(blocks[0].inner);
  if (parsed.openCount !== parsed.anchors.length) fail("malformed_next_step_anchor", where);
  if (parsed.anchors.length !== expected.length) {
    jobsStats.stray_anchors++;
    fail("next_step_anchor_count", where + " :: " + parsed.anchors.length + " vs " + expected.length);
    return expected.length;
  }
  for (let i = 0; i < expected.length; i++) {
    const a = parsed.anchors[i];
    if (!a.hasHref || a.href !== expected[i].href) {
      jobsStats.bad_hrefs++;
      fail("next_step_href_mismatch", where + " :: #" + i + " " + a.href + " vs " + expected[i].href);
    }
    if (a.text !== expected[i].label) {
      jobsStats.label_mismatches++;
      fail("next_step_label_mismatch", where + " :: #" + i + " " + a.text + " vs " + expected[i].label);
    }
    if (a.href.indexOf("/jobs/") !== -1) {
      jobsStats.bad_domains++;
      fail("next_step_jobs_link", where);
    }
  }
  return expected.length;
}

function verifyJobsEntry(html, result, uniqueLinks, expected, where, container, opts) {
  opts = opts || {};
  const all = parseAnchors(html);
  if (all.openCount !== all.anchors.length) fail("malformed_anchor", where);
  const jobsBlocks = parseBlocks(html, "result-jobs");
  if (jobsBlocks.length > 1) {
    jobsStats.duplicate_entries++;
    fail("duplicate_jobs_entry", where + " :: " + jobsBlocks.length);
  }
  const want = expected.jobs ? 1 : 0;
  if (jobsBlocks.length !== want) {
    if (want && !jobsBlocks.length) jobsStats.missing_entries++;
    else jobsStats.unexpected_entries++;
    fail("jobs_entry_count_mismatch", where + " :: got " + jobsBlocks.length + " want " + want + " state=" + expected.state);
  }
  if (jobsBlocks.length) {
    const block = jobsBlocks[0];
    if (block.attrs["data-jobs-context"] !== expected.mode) {
      fail("jobs_context_attr", where + " :: " + block.attrs["data-jobs-context"] + " vs " + expected.mode);
    }
    if (block.attrs["data-jobs-kind"] !== result.type) {
      fail("jobs_kind_attr", where + " :: " + block.attrs["data-jobs-kind"] + " vs " + result.type);
    }
    const parsed = parseAnchors(block.inner);
    if (parsed.anchors.length !== 1) {
      jobsStats.duplicate_entries += Math.max(0, parsed.anchors.length - 1);
      fail("jobs_anchor_count", where + " :: " + parsed.anchors.length);
    } else {
      const a = parsed.anchors[0];
      if (!a.hasHref || typeof a.href !== "string" || !a.href.trim()) {
        jobsStats.empty_hrefs++;
        fail("jobs_href_empty", where);
      } else if (a.href !== "/jobs/remote-rn/") {
        jobsStats.bad_hrefs++;
        if (/^https?:\/\//i.test(a.href) || a.href.indexOf("//") === 0) jobsStats.bad_domains++;
        fail("jobs_href_invalid", where + " :: " + a.href);
      }
      const wantLabel = JOB_LABELS[expected.mode][result.type] + " \u2192";
      if (a.text !== wantLabel) {
        jobsStats.label_mismatches++;
        fail("jobs_label_mismatch", where + " :: " + a.text + " vs " + wantLabel);
      }
    }
    const lower = decodeEntities(block.inner).toLowerCase();
    BANNED_JOBS_COPY.forEach(function (b) {
      if (lower.indexOf(b) !== -1) {
        jobsStats.copy_violations++;
        fail("jobs_copy_banned", where + " :: " + b);
      }
    });
    if (expected.mode === "sample" && lower.indexOf("historical research examples") === -1) {
      jobsStats.copy_violations++;
      fail("sample_jobs_copy_missing_historical", where);
    }
    if (expected.mode === "live" && lower.indexOf("not live openings") !== -1) {
      jobsStats.copy_violations++;
      fail("live_jobs_copy_claims_sample", where);
    }
    if (uniqueLinks.some(function (l) { return l.href === "/jobs/remote-rn/"; })) {
      jobsStats.duplicate_entries++;
      fail("jobs_href_duplicates_policy_link", where);
    }
  }
  // No anchors anywhere except policy links, the single contextual entry and
  // the exact next-step card links.
  const nextStepCount = opts.nextStepCount || 0;
  if (all.anchors.length !== uniqueLinks.length + jobsBlocks.length + nextStepCount) {
    jobsStats.stray_anchors++;
    fail("unexpected_anchor_count", where + " :: " + all.anchors.length + " vs " + (uniqueLinks.length + jobsBlocks.length + nextStepCount));
  }
  if (container && !opts.skipContainer) {
    const got = container.getAttribute("data-jobs-context");
    if (got !== expected.containerContext) {
      fail("container_jobs_context_attr", where + " :: " + got + " vs " + expected.containerContext);
    }
  }
}

function isEligible(compact, homeCode, targetCode, type) {
  return compact.slug === "nlc" && homeCode !== targetCode && (type === "yes" || type === "no" || type === "not-yet");
}

function expectedFor(compact, homeCode, targetCode, type, jobState) {
  // jobState: { usable: boolean, mode: "sample"|"live" }
  const eligible = isEligible(compact, homeCode, targetCode, type);
  if (eligible) {
    return {
      eligible: true,
      jobs: jobState.usable,
      mode: jobState.mode,
      state: jobState.state || "sample",
      containerContext: jobState.usable ? jobState.mode : "unavailable"
    };
  }
  return { eligible: false, jobs: false, mode: jobState.mode, state: jobState.state || "sample", containerContext: "" };
}

// ---- frozen M0 baseline (case-by-case, independent of candidate) ----------
function loadBaseline() {
  if (!fs.existsSync(baselinePath)) return null;
  const lines = fs.readFileSync(baselinePath, "utf8").split(/\r?\n/).filter((l) => l.trim());
  const header = lines.shift().split("\t");
  const map = {};
  for (const line of lines) {
    const cols = line.split("\t");
    const row = {};
    header.forEach(function (h, i) { row[h] = cols[i]; });
    map[row.key] = row;
  }
  return map;
}
function sha16(str) {
  return crypto.createHash("sha256").update(str, "utf8").digest("hex").slice(0, 16);
}

// ---- main matrix pass (off: no jobs config) -------------------------------
const total = compacts.length * states.length * states.length;
let sameState = 0;
let cross = 0;
let crossTypeCounts = { yes: 0, no: 0, "not-yet": 0, same_state: 0, other: 0 };
let sameStateTypeCounts = { yes: 0, no: 0, "not-yet": 0, same_state: 0, other: 0 };
let duplicateResultCount = 0;
let duplicateExtraLinks = 0;
let sameStateDupResults = 0;
let sameStateDupExtra = 0;
let crossDupResults = 0;
let crossDupExtra = 0;
let emptyLinkCount = 0;
let undefinedLinkCount = 0;
let undefinedHtmlCount = 0;
let renderedAnchors = 0;
let yesWithoutEligibilityNote = 0;
let yesWithEligibilityNote = 0;
let txHomeWrongLinkCount = 0;
let txHomeCases = 0;
let intoTxCases = 0;
let intoTxMissingLimit = 0;
let intoTxMissingTargetEntry = 0;
let targetEntryFirstMismatch = 0;
let targetEntryChecked = 0;
let reversalViolations = 0;

const CA_PATH_SELECTOR_EXPECT = {
  "counseling": {
    url: "https://www.bbs.ca.gov/applicants/lpcc",
    label: "Compare California LPCC application paths",
    ownPathSegment: "/lpcc",
    otherProfessionSegment: "/lcsw"
  },
  "social-work": {
    url: "https://www.bbs.ca.gov/applicants/lcsw",
    label: "Compare California LCSW application paths",
    ownPathSegment: "/lcsw",
    otherProfessionSegment: "/lpcc"
  }
};
let caPathSelectorCases = 0;
let caPathSelectorByCompact = { "counseling": 0, "social-work": 0 };
let caPathSelectorWrongPrimary = 0;
let caPathSelectorWrongLabel = 0;
let caPathSelectorPdfLinks = 0;
let caPathSelectorCrossProfession = 0;

const scenarioKeys = {
  "counseling:CA>TX": null,
  "counseling:TX>CA": null,
  "counseling:TX>CO": null,
  "nlc:TX>CA": null,
  "imlc:HI>WA": null,
  "imlc:TX>HI": null,
  "imlc:TX>NM": null,
  "nlc:TX>FL": null,
  "psypact:NY>FL": null,
  "social-work:OH>FL": null,
  "social-work:OH>CA": null
};

const eligibilityNote = T.ELIGIBILITY_NOTE || "";

// Current results retained for baseline digest + later mode passes.
const cases = [];

for (const compact of compacts) {
  for (const home of states) {
    for (const target of states) {
      const h = lookup(compact.slug, home.code);
      const t = lookup(compact.slug, target.code);
      if (!h || !t) {
        fail("lookup_missing", compact.slug + ":" + home.code + ">" + target.code);
        continue;
      }
      const where = compact.slug + ":" + home.code + ">" + target.code;
      const result = T.buildResult(compact, h, t);
      if (!result || typeof result !== "object") {
        fail("no_result", where);
        continue;
      }
      if (["yes", "no", "not-yet", "same_state"].indexOf(result.type) === -1) {
        fail("bad_type", where + " :: " + result.type);
      }
      checkString(result.verdict, where + " verdict");
      checkString(result.copy, where + " copy");
      if (result.note !== undefined && result.note !== null) checkString(result.note, where + " note");

      const links = Array.isArray(result.links) ? result.links : [];
      if (!links.length) fail("no_links", where);
      const seen = {};
      let localDup = 0;
      links.forEach(function (link) {
        if (!link || typeof link !== "object") { emptyLinkCount++; fail("bad_link_object", where); return; }
        const href = link.href;
        const label = link.label;
        if (typeof href !== "string" || !href.trim()) { emptyLinkCount++; fail("empty_href", where); return; }
        if (typeof label !== "string" || !label.trim()) { emptyLinkCount++; fail("empty_label", where); return; }
        if (/undefined|null/.test(href) || /undefined|null/.test(label)) { undefinedLinkCount++; fail("undefined_link", where + " :: " + href); }
        if (!(href.charAt(0) === "/" || href.indexOf("https://") === 0)) { fail("bad_href_scheme", where + " :: " + href); }
        if (seen[href]) localDup++;
        seen[href] = true;
      });
      if (localDup > 0) {
        duplicateResultCount++;
        duplicateExtraLinks += localDup;
        if (home.code === target.code) {
          sameStateDupResults++;
          sameStateDupExtra += localDup;
        } else {
          crossDupResults++;
          crossDupExtra += localDup;
        }
      }

      const uniqueLinks = links.map(function (l) { return { label: String(l.label), href: String(l.href) }; });
      // Deduplicate identically to the renderer for exact anchor comparison.
      const uniqueSeen = {};
      const expectedLinks = [];
      uniqueLinks.forEach(function (l) { if (!uniqueSeen[l.href]) { uniqueSeen[l.href] = true; expectedLinks.push(l); } });

      // --- off/no-config render: policy anchors exact, zero jobs entries ----
      const box = makeContainer();
      try {
        T.renderResult(box, result, compact, h, t);
      } catch (err) {
        fail("render_throw", where + " :: " + err.message);
      }
      if (typeof box.innerHTML !== "string" || !box.innerHTML) {
        fail("render_empty", where);
      } else {
        if (/undefined|null/.test(box.innerHTML)) { undefinedHtmlCount++; fail("undefined_html", where); }
        verifyPolicyAnchors(box.innerHTML, expectedLinks, where + " [off]");
        const parsed = parseAnchors(box.innerHTML);
        renderedAnchors += parsed.anchors.length;
        const nextStepCount = verifyNextStep(box.innerHTML, result, compact, h, t, where + " [off]");
        verifyJobsEntry(box.innerHTML, result, expectedLinks, {
          eligible: false, jobs: false, mode: "off", state: "off", containerContext: ""
        }, where + " [off]", box, { light: true, nextStepCount: nextStepCount });
      }

      // --- existing policy invariants (unchanged from M0 harness) -----------
      if (home.code === target.code) {
        sameState++;
        sameStateTypeCounts[result.type] = (sameStateTypeCounts[result.type] || 0) + 1;
        if (result.type !== "same_state") fail("same_state_wrong_type", where + " :: " + result.type);
        if (/may be available|available from/i.test(result.verdict)) fail("same_state_affirmative", where);
      } else {
        cross++;
        if (result.type === "same_state") fail("cross_same_state", where);
        crossTypeCounts[result.type] = (crossTypeCounts[result.type] || 0) + 1;

        if (target.code === "CA" && CA_PATH_SELECTOR_EXPECT[compact.slug]) {
          caPathSelectorCases++;
          caPathSelectorByCompact[compact.slug]++;
          const caExp = CA_PATH_SELECTOR_EXPECT[compact.slug];
          const first = links[0] || {};
          if (first.href !== caExp.url) {
            caPathSelectorWrongPrimary++;
            fail("ca_path_selector_wrong_primary", where + " :: " + (first.href || ""));
          }
          if (first.label !== caExp.label) {
            caPathSelectorWrongLabel++;
            fail("ca_path_selector_wrong_label", where + " :: " + (first.label || ""));
          }
          links.forEach(function (link) {
            const href = (link && typeof link.href === "string") ? link.href : "";
            if (/\.pdf($|\?)/i.test(href) || href.indexOf("/pdf/forms/") !== -1) {
              caPathSelectorPdfLinks++;
              fail("ca_path_selector_pdf_link", where + " :: " + href);
            }
            if (href.indexOf(caExp.otherProfessionSegment) !== -1) {
              caPathSelectorCrossProfession++;
              fail("ca_path_selector_cross_profession", where + " :: " + href);
            }
          });
        }

        if (result.type === "yes") {
          if (eligibilityNote) {
            if (result.note && result.note.indexOf(eligibilityNote) !== -1) yesWithEligibilityNote++;
            else { yesWithoutEligibilityNote++; fail("yes_missing_eligibility_note", where); }
          }
          if (!/may be available/i.test(result.verdict)) fail("yes_verdict_not_hedged", where + " :: " + result.verdict);
          if (/^Yes\b/.test(result.verdict)) fail("yes_verdict_starts_yes", where);
        }

        targetEntryChecked++;
        const expectedFirst = (t.route_type && t.endorsement_url)
          ? t.endorsement_url
          : "/compacts/" + compact.slug + "/" + t.state_slug + "/";
        const firstHref = links.length ? links[0].href : "";
        if (firstHref !== expectedFirst) {
          targetEntryFirstMismatch++;
          fail("target_entry_not_first", where + " :: " + firstHref + " expected " + expectedFirst);
        }

        if (T.isNoEndorsementRoute && T.isNoEndorsementRoute(h)) {
          txHomeCases++;
          links.forEach(function (link) {
            if (link && typeof link.href === "string" && link.href.indexOf("bhec.texas.gov") !== -1) {
              txHomeWrongLinkCount++;
              fail("tx_home_wrong_board_link", where + " :: " + link.href);
            }
          });
          if (!/Texas is not a member of the Counseling Compact and does not offer licensure by endorsement for LPCs/.test(result.copy)) {
            reversalViolations++;
            fail("tx_home_missing_limit", where);
          }
          const expectedTargetHref = (t.route_type && t.endorsement_url)
            ? t.endorsement_url
            : "/compacts/" + compact.slug + "/" + t.state_slug + "/";
          if (links.length && links[0].href !== expectedTargetHref) {
            reversalViolations++;
            fail("tx_home_not_target_focused", where + " :: " + links[0].href);
          }
        }

        if (compact.slug === "counseling" && t.code === "TX") {
          intoTxCases++;
          if (result.type !== "no") fail("into_tx_type", where + " :: " + result.type);
          if (result.verdict.indexOf("does not offer licensure by endorsement for LPCs") === -1) {
            intoTxMissingLimit++;
            fail("into_tx_missing_limit", where + " :: " + result.verdict);
          }
          const hasBhec = links.some(function (l) { return l && l.href === t.endorsement_url; });
          if (!hasBhec) {
            intoTxMissingTargetEntry++;
            fail("into_tx_missing_bhec", where);
          }
        }

        if (h.route_type && h.endorsement_url && t.route_type && t.endorsement_url && h.endorsement_url !== t.endorsement_url) {
          if (result.type === "no" && links.length && links[0].href === h.endorsement_url) {
            reversalViolations++;
            fail("home_board_as_target_entry", where);
          }
        }
      }

      const key = compact.slug + ":" + home.code + ">" + target.code;
      if (Object.prototype.hasOwnProperty.call(scenarioKeys, key)) {
        scenarioKeys[key] = {
          type: result.type,
          verdict: result.verdict,
          copy: result.copy,
          note: result.note,
          links: links.map(function (l) { return { label: l.label, href: l.href }; })
        };
      }
      cases.push({ compact: compact, home: h, target: t, result: result, expectedLinks: expectedLinks, key: key });
    }
  }
}

// ---- scenario assertions (explicit, independent of loop invariants) -------
const scenarioChecks = [];
function expect(ok, name, detail) {
  scenarioChecks.push({ name: name, pass: !!ok, detail: detail || "" });
  if (!ok) fail("scenario_" + name, detail || name);
}
function hasHref(sc, part) {
  return !!sc && sc.links.some(function (l) { return l.href.indexOf(part) !== -1; });
}
const s = scenarioKeys;
expect(s["counseling:CA>TX"] && s["counseling:CA>TX"].type === "no", "ca_to_tx_no");
expect(s["counseling:CA>TX"] && /does not offer licensure by endorsement for LPCs/.test(s["counseling:CA>TX"].verdict), "ca_to_tx_limit_verdict");
expect(s["counseling:CA>TX"] && s["counseling:CA>TX"].links[0].href.indexOf("bhec.texas.gov") !== -1, "ca_to_tx_primary_bhec");
expect(s["counseling:CA>TX"] && s["counseling:CA>TX"].links[0].label.indexOf("Texas LPC requirements") !== -1, "ca_to_tx_primary_label");
expect(s["counseling:TX>CA"] && s["counseling:TX>CA"].type === "no", "tx_to_ca_no");
expect(s["counseling:TX>CA"] && /Texas is not a member of the Counseling Compact and does not offer licensure by endorsement for LPCs/.test(s["counseling:TX>CA"].copy), "tx_to_ca_home_limit");
expect(s["counseling:TX>CA"] && /California/.test(s["counseling:TX>CA"].copy) && /California/.test(s["counseling:TX>CA"].verdict), "tx_to_ca_target_named");
expect(s["counseling:TX>CA"] && s["counseling:TX>CA"].links[0].href === CA_PATH_SELECTOR_EXPECT["counseling"].url, "tx_to_ca_primary_lpcc_path_selector");
expect(s["counseling:TX>CA"] && s["counseling:TX>CA"].links[0].label === CA_PATH_SELECTOR_EXPECT["counseling"].label, "tx_to_ca_primary_lpcc_label");
expect(s["counseling:TX>CA"] && /Path A and Path B/.test(s["counseling:TX>CA"].copy), "tx_to_ca_path_note");
expect(s["counseling:TX>CA"] && !s["counseling:TX>CA"].links.some(function (l) { return /\.pdf($|\?)/i.test(l.href) || l.href.indexOf("/pdf/forms/") !== -1; }), "tx_to_ca_no_pdf_link");
expect(s["counseling:TX>CA"] && !hasHref(s["counseling:TX>CA"], "bhec.texas.gov"), "tx_to_ca_no_texas_board_link");
expect(s["counseling:TX>CA"] && !hasHref(s["counseling:TX>CA"], "/lcsw"), "tx_to_ca_no_cross_profession_link");
expect(s["counseling:TX>CO"] && s["counseling:TX>CO"].type === "no", "tx_to_co_no_pathway");
expect(s["counseling:TX>CO"] && /No pathway yet/.test(s["counseling:TX>CO"].verdict), "tx_to_co_no_pathway_yet_verdict");
expect(s["counseling:TX>CO"] && /Texas is not a member of the Counseling Compact and does not offer licensure by endorsement for LPCs/.test(s["counseling:TX>CO"].copy), "tx_to_co_home_limit");
expect(s["counseling:TX>CO"] && /Colorado has enacted the Counseling Compact but is not yet issuing/.test(s["counseling:TX>CO"].copy), "tx_to_co_target_status");
expect(s["counseling:TX>CO"] && s["counseling:TX>CO"].links[0].href === "/compacts/counseling/colorado/", "tx_to_co_primary_colorado");
expect(s["counseling:TX>CO"] && !hasHref(s["counseling:TX>CO"], "bhec.texas.gov"), "tx_to_co_no_texas_board_link");
expect(s["nlc:TX>CA"] && s["nlc:TX>CA"].type === "no", "nlc_tx_ca_no");
expect(s["nlc:TX>CA"] && /California is not an NLC state/.test(s["nlc:TX>CA"].verdict), "nlc_tx_ca_nonmember_verdict");
expect(s["nlc:TX>CA"] && s["nlc:TX>CA"].links[0].href.indexOf("rn.ca.gov") !== -1, "nlc_tx_ca_brn_entry");
expect(s["imlc:HI>WA"] && s["imlc:HI>WA"].type === "no", "imlc_hi_wa_no");
expect(s["imlc:HI>WA"] && /Hawaii cannot serve as State of Principal License \(non-SPL IMLC state\)/.test(s["imlc:HI>WA"].verdict), "imlc_hi_wa_non_spl_verdict");
expect(s["imlc:HI>WA"] && /cannot serve as your State of Principal License \(SPL\)/.test(s["imlc:HI>WA"].copy), "imlc_hi_wa_non_spl_copy");
expect(s["imlc:TX>HI"] && s["imlc:TX>HI"].type === "yes", "imlc_tx_hi_yes");
expect(s["imlc:TX>HI"] && /Hawaii can issue a license but cannot serve as your State of Principal License/.test(s["imlc:TX>HI"].copy), "imlc_tx_hi_destination_role");
expect(s["imlc:TX>HI"] && s["imlc:TX>HI"].links.some(function (l) { return l.href === "/compacts/imlc/hawaii/"; }), "imlc_tx_hi_hawaii_record");
expect(s["imlc:TX>NM"] && s["imlc:TX>NM"].type === "yes", "imlc_tx_nm_yes");
expect(s["imlc:TX>NM"] && /A compact pathway may be available from Texas to New Mexico/.test(s["imlc:TX>NM"].verdict), "imlc_tx_nm_status");
expect(s["nlc:TX>FL"] && s["nlc:TX>FL"].type === "yes", "nlc_tx_fl_yes");
expect(s["nlc:TX>FL"] && /A compact pathway may be available from Texas to Florida\./.test(s["nlc:TX>FL"].verdict), "nlc_tx_fl_hedged_verdict");
expect(s["nlc:TX>FL"] && /primary residence/.test(s["nlc:TX>FL"].copy), "nlc_tx_fl_primary_residence");
expect(s["social-work:OH>CA"] && s["social-work:OH>CA"].type === "no", "oh_to_ca_social_work_no");
expect(s["social-work:OH>CA"] && /California is not a member/.test(s["social-work:OH>CA"].verdict), "oh_to_ca_social_work_target_named");
expect(s["social-work:OH>CA"] && s["social-work:OH>CA"].links[0].href === CA_PATH_SELECTOR_EXPECT["social-work"].url, "oh_to_ca_social_work_primary_lcsw_path_selector");
expect(s["social-work:OH>CA"] && s["social-work:OH>CA"].links[0].label === CA_PATH_SELECTOR_EXPECT["social-work"].label, "oh_to_ca_social_work_primary_lcsw_label");
expect(s["social-work:OH>CA"] && /Path A and Path B/.test(s["social-work:OH>CA"].copy), "oh_to_ca_social_work_path_note");
expect(s["social-work:OH>CA"] && !s["social-work:OH>CA"].links.some(function (l) { return /\.pdf($|\?)/i.test(l.href) || l.href.indexOf("/pdf/forms/") !== -1; }), "oh_to_ca_social_work_no_pdf_link");
expect(s["social-work:OH>CA"] && !hasHref(s["social-work:OH>CA"], "/lpcc"), "oh_to_ca_social_work_no_cross_profession_link");
expect(caPathSelectorCases === 100, "ca_path_selector_cases_100", "cases=" + caPathSelectorCases);
expect(caPathSelectorByCompact["counseling"] === 50, "ca_path_selector_counseling_50", "cases=" + caPathSelectorByCompact["counseling"]);
expect(caPathSelectorByCompact["social-work"] === 50, "ca_path_selector_social_work_50", "cases=" + caPathSelectorByCompact["social-work"]);
expect(caPathSelectorWrongPrimary === 0, "ca_path_selector_wrong_primary_zero", "count=" + caPathSelectorWrongPrimary);
expect(caPathSelectorWrongLabel === 0, "ca_path_selector_wrong_label_zero", "count=" + caPathSelectorWrongLabel);
expect(caPathSelectorPdfLinks === 0, "ca_path_selector_pdf_links_zero", "count=" + caPathSelectorPdfLinks);
expect(caPathSelectorCrossProfession === 0, "ca_path_selector_cross_profession_zero", "count=" + caPathSelectorCrossProfession);
expect(sameStateDupResults === 0, "same_state_duplicates_zero", "count=" + sameStateDupResults);
expect(crossDupResults === 0, "cross_state_duplicates_zero", "count=" + crossDupResults);

// ---- Wave 2 scenario assertions (IMLC non-SPL + next-step card) ------------
const wave2Checks = [];
function w2(ok, name, detail) {
  wave2Checks.push({ name: name, pass: !!ok, detail: detail || "" });
  if (!ok) fail("wave2_" + name, detail || name);
}
const caseByKey = {};
cases.forEach(function (c) { caseByKey[c.key] = c; });
function w2Case(key) { return caseByKey[key] || null; }
const hiCa = w2Case("imlc:HI>CA");
w2(hiCa && hiCa.result.type === "no", "imlc_hi_ca_type_no");
w2(hiCa && /Hawaii cannot serve as State of Principal License \(non-SPL IMLC state\)/.test(hiCa.result.verdict), "imlc_hi_ca_verdict_both_facts", hiCa && hiCa.result.verdict);
w2(hiCa && /California is not a member under the IMLC/.test(hiCa.result.verdict), "imlc_hi_ca_target_status_named", hiCa && hiCa.result.verdict);
w2(hiCa && /no active IMLC pathway connects Hawaii to California/.test(hiCa.result.copy), "imlc_hi_ca_copy_states_no_pathway", hiCa && hiCa.result.copy);
w2(hiCa && hiCa.result.links.some(function (l) { return l.href === "/compacts/imlc/california/"; }), "imlc_hi_ca_target_record_link");
const vtNy = w2Case("imlc:VT>NY");
w2(vtNy && vtNy.result.type === "no" && /Vermont cannot serve as State of Principal License \(non-SPL IMLC state\), and New York is pending legislation under the IMLC/.test(vtNy.result.verdict), "imlc_vt_ny_verdict_both_facts", vtNy && vtNy.result.verdict);
w2(vtNy && vtNy.result.links.some(function (l) { return l.href === "/compacts/imlc/new-york/"; }), "imlc_vt_ny_target_record_link");
const hiWa = w2Case("imlc:HI>WA");
w2(hiWa && hiWa.result.type === "no" && hiWa.result.verdict === "No \u2014 Hawaii cannot serve as State of Principal License (non-SPL IMLC state)", "imlc_hi_wa_verdict_unchanged", hiWa && hiWa.result.verdict);

function w2NextStep(key) {
  const c = w2Case(key);
  if (!c) return { html: "", result: null };
  return { html: T.nextStepPlaybookHtml(c.result, c.compact, c.home, c.target) || "", result: c.result, c: c };
}
const nsIl = w2NextStep("nlc:TX>IL");
w2(nsIl.result && nsIl.result.type === "no" && nsIl.html.indexOf('href="/guides/illinois-rn-license-endorsement/"') !== -1 && nsIl.html.indexOf("Illinois RN license endorsement guide") !== -1, "next_step_nlc_il_guide");
w2(nsIl.html.indexOf('href="/pricing/"') !== -1, "next_step_nlc_il_keeps_pricing");
const nsMa = w2NextStep("nlc:CA>MA");
w2(nsMa.result && nsMa.result.type === "no" && nsMa.html.indexOf('href="/guides/massachusetts-rn-license-endorsement/"') !== -1 && nsMa.html.indexOf("Massachusetts RN license endorsement guide") !== -1, "next_step_nlc_ma_guide");
const nsTxLpc = w2NextStep("counseling:CA>TX");
w2(nsTxLpc.result && nsTxLpc.result.type === "no" && nsTxLpc.html.indexOf('href="/guides/texas-lpc-license-requirements/"') !== -1 && nsTxLpc.html.indexOf("Texas LPC license requirements guide") !== -1, "next_step_counseling_tx_lpc_guide");
w2(nsTxLpc.html.indexOf("/pricing/") === -1 && nsTxLpc.html.indexOf("25-route tracker") === -1 && nsTxLpc.html.indexOf("State-to-State Playbook") === -1, "next_step_tx_lpc_no_paid_playbook_pitch", nsTxLpc.html.replace(/<[^>]*>/g, " ").slice(0, 240));
const nsCa = w2NextStep("nlc:TX>CA");
w2(nsCa.html.indexOf('href="/pricing/"') !== -1 && nsCa.html.indexOf('href="/guides/california-rn-endorsement/"') !== -1, "next_step_nlc_ca_keeps_pricing_and_guide");
const nsSw = w2NextStep("social-work:TX>WA");
w2(nsSw.result && nsSw.result.type === "not-yet" && nsSw.html.indexOf('href="/guides/social-work-compact-2027-timeline/"') !== -1 && nsSw.html.indexOf('href="/pricing/"') !== -1, "next_step_social_work_keeps_guide_and_pricing");
const nsYes = w2NextStep("nlc:TX>FL");
w2(nsYes.result && nsYes.result.type === "yes" && nsYes.html === "", "next_step_yes_renders_nothing");

// ---- baseline comparison (case-by-case, independent of candidate) ---------
// Wave 2 intentionally fixes the IMLC non-SPL member branch when the target
// state is not active (HI/VT home x AK, CA, MA, NM, NY, OR, RI, SC, VA):
// both facts are now stated and the target record link is always included.
// The M0 baseline TSV stays frozen (sha256-locked by test_m4_release.py), so
// these exact keys are recorded here as audited intentional changes. Only the
// policy text and (at most) one additional target record link may differ; the
// result type, verdict direction and primary link must stay identical.
const WAVE2_INTENTIONAL_BASELINE_KEYS = {};
[
  "imlc:HI>AK", "imlc:HI>CA", "imlc:HI>MA", "imlc:HI>NM", "imlc:HI>NY",
  "imlc:HI>OR", "imlc:HI>RI", "imlc:HI>SC", "imlc:HI>VA",
  "imlc:VT>AK", "imlc:VT>CA", "imlc:VT>MA", "imlc:VT>NM", "imlc:VT>NY",
  "imlc:VT>OR", "imlc:VT>RI", "imlc:VT>SC", "imlc:VT>VA"
].forEach(function (key) {
  WAVE2_INTENTIONAL_BASELINE_KEYS[key] = "Wave 2: IMLC non-SPL home + non-active target now states both facts and links the target record";
});
const WAVE2_INTENTIONAL_BASELINE_REASON = "Wave 2: IMLC non-SPL home + non-active target now states both facts and links the target record";
// P1-03: the 2027-01-01 official-map recheck moved Florida and Indiana social
// work from not-a-member to pending legislation (HB 45 / SB 66 and SB 63).
// Any social-work pair whose home or target is FL or IN legitimately changes
// its verdict text, and a not-yet-issuing home now reports "not-yet" instead of
// "no". Links must stay byte-identical; no other compact may drift.
const P103_INTENTIONAL_BASELINE_REASON = "P1-03: social-work FL/IN reclassified to pending legislation (official map recheck 2027-01-01)";
// R2: New Mexico moved from implementing to active in the IMLC official map on
// 2027-01-01 (colorkey "issuing loq", date 1/1/2027). Only pairs involving
// IMLC + NM may drift from the frozen M0 baseline.
const R2_INTENTIONAL_BASELINE_REASON = "R2: IMLC New Mexico reclassified from implementing to active (official map check 2027-01-02)";
function isR2IntentionalChange(c, b, cur) {
  const slug = c.compact && c.compact.slug ? c.compact.slug : c.compact;
  const homeCode = c.home && c.home.code ? c.home.code : c.home;
  const targetCode = c.target && c.target.code ? c.target.code : c.target;
  return slug === "imlc" && (homeCode === "NM" || targetCode === "NM");
}
function isP103IntentionalChange(c, b, cur) {
  const slug = c.compact && c.compact.slug ? c.compact.slug : c.compact;
  const homeCode = c.home && c.home.code ? c.home.code : c.home;
  const targetCode = c.target && c.target.code ? c.target.code : c.target;
  if (slug !== "social-work") return false;
  if (["FL", "IN"].indexOf(homeCode) === -1 && ["FL", "IN"].indexOf(targetCode) === -1) return false;
  if (cur.links_sha16 !== b.links_sha16 || cur.link_count !== b.link_count || cur.primary_href !== b.primary_href) return false;
  if (cur.type !== b.type && !(b.type === "no" && cur.type === "not-yet")) return false;
  return true;
}
let baselineReport = null;
if (baselinePath && fs.existsSync(baselinePath) && mode !== "baseline") {
  const baseline = loadBaseline();
  const diffs = [];
  const intentional = [];
  let missing = 0, extra = 0, typeDiffs = 0, textDiffs = 0, linkDiffs = 0;
  let unexpectedWeight = 0, intentionalWeight = 0;
  const seenKeys = {};
  for (const c of cases) {
    seenKeys[c.key] = true;
    const b = baseline[c.key];
    if (!b) { missing++; unexpectedWeight++; if (diffs.length < 25) diffs.push({ key: c.key, reason: "missing_in_baseline" }); continue; }
    const links = c.expectedLinks;
    const cur = {
      type: c.result.type,
      text_sha16: sha16(JSON.stringify({ verdict: c.result.verdict, copy: c.result.copy, note: c.result.note || "" })),
      links_sha16: sha16(JSON.stringify(links)),
      link_count: String(links.length),
      primary_href: links.length ? links[0].href : ""
    };
    const changed = {};
    let weight = 0;
    if (cur.type !== b.type) { typeDiffs++; changed.type = { baseline: b.type, current: cur.type }; weight++; }
    if (cur.text_sha16 !== b.text_sha16) { textDiffs++; changed.policy_text = true; weight++; }
    if (cur.links_sha16 !== b.links_sha16 || cur.link_count !== b.link_count || cur.primary_href !== b.primary_href) {
      linkDiffs++;
      changed.original_links = { baseline_primary: b.primary_href, current_primary: cur.primary_href, baseline_count: b.link_count, current_count: cur.link_count };
      weight++;
    }
    if (!weight) continue;
    const allowed = Object.prototype.hasOwnProperty.call(WAVE2_INTENTIONAL_BASELINE_KEYS, c.key) &&
      cur.type === b.type &&
      cur.primary_href === b.primary_href &&
      Number(cur.link_count) >= Number(b.link_count) &&
      Number(cur.link_count) - Number(b.link_count) <= 1;
    if (allowed) {
      intentionalWeight += weight;
      intentional.push(Object.assign({ key: c.key, reason: WAVE2_INTENTIONAL_BASELINE_REASON }, changed));
    } else if (isP103IntentionalChange(c, b, cur)) {
      intentionalWeight += weight;
      intentional.push(Object.assign({ key: c.key, reason: P103_INTENTIONAL_BASELINE_REASON }, changed));
    } else if (isR2IntentionalChange(c, b, cur)) {
      intentionalWeight += weight;
      intentional.push(Object.assign({ key: c.key, reason: R2_INTENTIONAL_BASELINE_REASON }, changed));
    } else {
      unexpectedWeight += weight;
      diffs.push(Object.assign({ key: c.key }, changed));
    }
  }
  for (const key of Object.keys(baseline)) {
    if (!seenKeys[key]) { extra++; unexpectedWeight++; if (diffs.length < 25) diffs.push({ key: key, reason: "extra_in_candidate" }); }
  }
  baselineReport = {
    source: path.basename(baselinePath),
    baseline_cases: Object.keys(baseline).length,
    cases_compared: cases.length,
    missing_in_baseline: missing,
    extra_in_candidate: extra,
    policy_type_diffs: typeDiffs,
    policy_text_diffs: textDiffs,
    original_link_diffs: linkDiffs,
    intentional_changes: intentional.length,
    intentional_change_weight: intentionalWeight,
    intentional_keys: intentional.map(function (item) { return item.key; }),
    intentional_reason: [
      WAVE2_INTENTIONAL_BASELINE_REASON,
      ...(intentional.some(function (item) { return item.reason === P103_INTENTIONAL_BASELINE_REASON; }) ? [P103_INTENTIONAL_BASELINE_REASON] : []),
      ...(intentional.some(function (item) { return item.reason === R2_INTENTIONAL_BASELINE_REASON; }) ? [R2_INTENTIONAL_BASELINE_REASON] : [])
    ].join(" | "),
    unexpected_changes: unexpectedWeight,
    conclusion_diffs: typeDiffs,
    sample_diffs: diffs.slice(0, 25)
  };
  if (baselineReport.unexpected_changes > 0) fail("baseline_unexpected_changes", JSON.stringify(baselineReport.sample_diffs.slice(0, 5)));
}

// ---- sample-mode full matrix (15,606) --------------------------------------
async function runSample() {
  activeConfig = { mode: "sample", page: "/jobs/remote-rn/", sampleDate: "2026-12-18", sampleDateText: "December 18, 2026" };
  const stat = { cases: 0, eligible_expected: 0, entries: 0, unexpected: 0, missing: 0, label_mismatches: 0, policy_mismatches: 0 };
  const before = {
    missing: jobsStats.missing_entries, unexpected: jobsStats.unexpected_entries,
    label: jobsStats.label_mismatches, policy: jobsStats.policy_anchor_mismatches
  };
  for (const c of cases) {
    stat.cases++;
    const expected = expectedFor(c.compact, c.home.code, c.target.code, c.result.type, { usable: true, mode: "sample", state: "sample" });
    if (expected.eligible) stat.eligible_expected++;
    const box = makeContainer();
    T.renderResult(box, c.result, c.compact, c.home, c.target);
    if (parseBlocks(box.innerHTML, "result-jobs").length) stat.entries++;
    // verifyJobsEntry parses anchors; policy anchors checked exact too.
    verifyPolicyAnchors(box.innerHTML, c.expectedLinks, c.key + " [sample]");
    const nextStepCount = verifyNextStep(box.innerHTML, c.result, c.compact, c.home, c.target, c.key + " [sample]");
    verifyJobsEntry(box.innerHTML, c.result, c.expectedLinks, expected, c.key + " [sample]", box, { light: true, nextStepCount: nextStepCount });
    if (/undefined|null/.test(box.innerHTML)) { undefinedHtmlCount++; fail("undefined_html", c.key + " [sample]"); }
  }
  stat.unexpected = jobsStats.unexpected_entries - before.unexpected;
  stat.missing = jobsStats.missing_entries - before.missing;
  stat.label_mismatches = jobsStats.label_mismatches - before.label;
  stat.policy_mismatches = jobsStats.policy_anchor_mismatches - before.policy;
  jobsStats.modes.sample = stat;
  activeConfig = null;
}

// ---- live-mode full matrix across 16 API states ---------------------------
function iso(offsetMs) { return new Date(Date.now() + offsetMs).toISOString(); }
function liveJob(overrides) {
  return Object.assign({
    employer_id: "centene",
    employer_name: "Centene",
    source_job_id: "1676761",
    title: "Clinical Review Nurse",
    role_family: "utilization_review",
    canonical_url: "https://jobs.centene.com/us/en/jobs/1676761/clinical-review-nurse/",
    apply_url: "https://centene.wd5.myworkdayjobs.com/Centene_External/job/1676761/apply",
    remote_type: "fully_remote",
    compact_rule: "accepted",
    compact_preferred: false,
    last_verified_at: iso(-3600 * 1000),
    valid_until: iso(47 * 3600 * 1000)
  }, overrides || {});
}
function livePayload(jobs, extra) {
  return Object.assign({
    generated_at: iso(0),
    valid_until: jobs.length && jobs[0].valid_until ? jobs[0].valid_until : "",
    status: jobs.length ? "ok" : "empty",
    total: jobs.length,
    employer_count: jobs.length ? 1 : 0,
    jobs: jobs
  }, extra || {});
}
const LIVE_STATES = [
  { id: "valid", usable: true, fetch: { kind: "ok", payload: function () { return livePayload([liveJob()]); } } },
  { id: "partial_valid", usable: true, fetch: { kind: "ok", payload: function () { return livePayload([liveJob(), liveJob({ source_job_id: "OLD-1", last_verified_at: iso(-3600 * 1000), valid_until: iso(-1000) })]); } } },
  { id: "jobs_empty_object", usable: false, fetch: { kind: "ok", payload: function () { return livePayload([{}], { total: 1, employer_count: 1, valid_until: iso(3600 * 1000) }); } } },
  { id: "all_expired", usable: false, fetch: { kind: "ok", payload: function () { return livePayload([liveJob({ last_verified_at: iso(-3600 * 1000), valid_until: iso(-1000) })]); } } },
  { id: "missing_fields", usable: false, fetch: { kind: "ok", payload: function () { const j = liveJob(); delete j.title; delete j.apply_url; return livePayload([j]); } } },
  { id: "status_empty", usable: false, fetch: { kind: "ok", payload: function () { return livePayload([], { status: "empty", generated_at: iso(0), valid_until: "" }); } } },
  { id: "status_degraded", usable: false, fetch: { kind: "ok", payload: function () { return livePayload([], { status: "degraded", generated_at: iso(0), valid_until: "" }); } } },
  { id: "status_unavailable", usable: false, fetch: { kind: "ok", payload: function () { return livePayload([], { status: "unavailable", generated_at: iso(0), valid_until: "" }); } } },
  { id: "unknown_status", usable: false, fetch: { kind: "ok", payload: function () { return livePayload([liveJob()], { status: "mystery" }); } } },
  { id: "generated_future", usable: false, fetch: { kind: "ok", payload: function () { return livePayload([liveJob()], { generated_at: iso(2 * 3600 * 1000) }); } } },
  { id: "generated_stale", usable: false, fetch: { kind: "ok", payload: function () { return livePayload([liveJob()], { generated_at: iso(-49 * 3600 * 1000) }); } } },
  { id: "future_verified", usable: false, fetch: { kind: "ok", payload: function () { return livePayload([liveJob({ last_verified_at: iso(2 * 3600 * 1000), valid_until: iso(48 * 3600 * 1000) })]); } } },
  { id: "http_503", usable: false, fetch: { kind: "http503" } },
  { id: "invalid_apply_url", usable: false, fetch: { kind: "ok", payload: function () { return livePayload([liveJob({ apply_url: "http://insecure.example/apply" })]); } } },
  { id: "bad_total", usable: false, fetch: { kind: "ok", payload: function () { return livePayload([liveJob()], { total: 2 }); } } },
  { id: "empty_with_jobs", usable: false, fetch: { kind: "ok", payload: function () { return livePayload([liveJob()], { status: "empty" }); } } }
];

async function runLive() {
  activeConfig = { mode: "live", page: "/jobs/remote-rn/", api: "/api/jobs/remote-rn", timeoutMs: 10000, ttlHours: 48, refreshMinutes: 5 };
  for (const st of LIVE_STATES) {
    // Wave 2: checker.js caches the jobs availability probe for ~60s in
    // memory; each mocked API state must start from a cold cache.
    if (T.resetJobsProbeCache) T.resetJobsProbeCache();
    const before = {
      missing: jobsStats.missing_entries, unexpected: jobsStats.unexpected_entries,
      label: jobsStats.label_mismatches, policy: jobsStats.policy_anchor_mismatches,
      stray: jobsStats.stray_anchors, empty: jobsStats.empty_hrefs, bad: jobsStats.bad_hrefs
    };
    fetchMode = { kind: st.fetch.kind === "ok" ? "ok" : st.fetch.kind, payload: st.fetch.kind === "ok" ? st.fetch.payload() : null };
    const stat = { state: st.id, usable_expected: st.usable, cases: 0, eligible_expected: 0, entries: 0, unavailable_attrs: 0, unexpected: 0, missing: 0, label_mismatches: 0, policy_mismatches: 0, stray_anchors: 0 };
    // checker.js deliberately drops async responses whose sequence is stale, so
    // each eligible case is rendered and allowed to settle before the next one
    // (mirrors one visible result at a time in the browser).
    async function settle() {
      for (let i = 0; i < 10; i++) await Promise.resolve();
    }
    for (const c of cases) {
      stat.cases++;
      // Build the expected classification with the same rule the page uses.
      const expected = expectedFor(c.compact, c.home.code, c.target.code, c.result.type, { usable: st.usable && st.fetch.kind === "ok", mode: "live", state: st.id });
      const box = makeContainer();
      T.renderResult(box, c.result, c.compact, c.home, c.target);
      if (expected.eligible) {
        stat.eligible_expected++;
        await settle();
        if (parseBlocks(box.innerHTML, "result-jobs").length) stat.entries++;
        if (box.getAttribute("data-jobs-context") === "unavailable") stat.unavailable_attrs++;
        verifyPolicyAnchors(box.innerHTML, c.expectedLinks, c.key + " [live:" + st.id + "]");
        const nextStepCount = verifyNextStep(box.innerHTML, c.result, c.compact, c.home, c.target, c.key + " [live:" + st.id + "]");
        verifyJobsEntry(box.innerHTML, c.result, c.expectedLinks, expected, c.key + " [live:" + st.id + "]", box, { light: true, nextStepCount: nextStepCount });
      } else {
        const nextStepCount = verifyNextStep(box.innerHTML, c.result, c.compact, c.home, c.target, c.key + " [live:" + st.id + "]");
        verifyJobsEntry(box.innerHTML, c.result, c.expectedLinks, expected, c.key + " [live:" + st.id + "]", box, { skipContainer: true, nextStepCount: nextStepCount });
      }
      if (/undefined|null/.test(box.innerHTML)) { undefinedHtmlCount++; fail("undefined_html", c.key + " [live:" + st.id + "]"); }
    }
    stat.unexpected = jobsStats.unexpected_entries - before.unexpected;
    stat.missing = jobsStats.missing_entries - before.missing;
    stat.label_mismatches = jobsStats.label_mismatches - before.label;
    stat.policy_mismatches = jobsStats.policy_anchor_mismatches - before.policy;
    stat.stray_anchors = jobsStats.stray_anchors - before.stray;
    jobsStats.live_states[st.id] = stat;
  }
  activeConfig = null;
  fetchMode = { kind: "reject" };
}

function summarizeJobStats() {
  const sample = jobsStats.modes.sample || {};
  const live = jobsStats.live_states || {};
  let liveEntries = 0, liveMismatch = 0, liveUnavailable = 0;
  Object.keys(live).forEach(function (k) {
    liveEntries += live[k].entries || 0;
    liveUnavailable += live[k].unavailable_attrs || 0;
    liveMismatch += (live[k].unexpected || 0) + (live[k].missing || 0) + (live[k].label_mismatches || 0) + (live[k].policy_mismatches || 0) + (live[k].stray_anchors || 0);
  });
  return {
    off_expected_entries: 0, off_actual_entries: 0, off_mismatches: 0,
    sample_expected_entries: sample.eligible_expected || 0,
    sample_actual_entries: sample.entries || 0,
    sample_mismatches: (sample.unexpected || 0) + (sample.missing || 0) + (sample.label_mismatches || 0) + (sample.policy_mismatches || 0),
    live_states_tested: Object.keys(live).length,
    live_expected_valid_entries: (live.valid ? live.valid.eligible_expected : 0) + (live.partial_valid ? live.partial_valid.eligible_expected : 0),
    live_actual_valid_entries: (live.valid ? live.valid.entries : 0) + (live.partial_valid ? live.partial_valid.entries : 0),
    live_unavailable_attrs_on_untrusted: liveUnavailable,
    live_mismatches: liveMismatch,
    duplicate_entries: jobsStats.duplicate_entries,
    bad_hrefs: jobsStats.bad_hrefs,
    empty_hrefs: jobsStats.empty_hrefs,
    bad_domains: jobsStats.bad_domains,
    label_mismatches: jobsStats.label_mismatches,
    copy_violations: jobsStats.copy_violations,
    policy_anchor_mismatches: jobsStats.policy_anchor_mismatches,
    stray_anchors: jobsStats.stray_anchors,
    unexpected_entries: jobsStats.unexpected_entries,
    missing_entries: jobsStats.missing_entries,
    per_mode: jobsStats.modes,
    per_live_state: jobsStats.live_states
  };
}

// ---- Wave 2 checker.js DOM / tool scenarios --------------------------------
function makeFakeEl(tag) {
  const el = {
    tagName: String(tag || "div").toUpperCase(),
    value: "",
    hidden: false,
    innerHTML: "",
    textContent: "",
    className: "",
    type: "",
    style: {},
    dataset: {},
    attrs: {},
    children: [],
    parentNode: null,
    nextSibling: null,
    _listeners: {},
    setAttribute: function (k, v) { this.attrs[k] = String(v); },
    getAttribute: function (k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; },
    removeAttribute: function (k) { delete this.attrs[k]; },
    addEventListener: function (type, fn) { (this._listeners[type] = this._listeners[type] || []).push(fn); },
    dispatch: function (type, ev) {
      const event = ev || { preventDefault: function () {} };
      (el._listeners[type] || []).forEach(function (fn) { fn.call(el, event); });
    },
    appendChild: function (child) { child.parentNode = el; el.children.push(child); return child; },
    insertBefore: function (child, ref) {
      child.parentNode = el;
      const i = el.children.indexOf(ref);
      if (i === -1) el.children.push(child); else el.children.splice(i, 0, child);
      return child;
    },
    removeChild: function (child) {
      const i = el.children.indexOf(child);
      if (i !== -1) el.children.splice(i, 1);
      child.parentNode = null;
      return child;
    },
    querySelector: function () { return null; },
    querySelectorAll: function () { return []; },
    scrollIntoView: function () {},
    select: function () {},
    closest: function () { return null; }
  };
  return el;
}
function findFakeByAttr(el, name) {
  if (!el) return null;
  if (el.getAttribute && el.getAttribute(name) !== null) return el;
  const kids = el.children || [];
  for (let i = 0; i < kids.length; i++) {
    const hit = findFakeByAttr(kids[i], name);
    if (hit) return hit;
  }
  return null;
}
const DOM_HOOK = `
globalThis.__W2_DOM__ = {
  initChecker: initChecker,
  buildResult: buildResult,
  renderResult: renderResult,
  jobsAvailable: jobsAvailable,
  resetJobsProbeCache: typeof resetJobsProbeCache === "function" ? resetJobsProbeCache : null
};
`;
function createDomSandbox(opts) {
  opts = opts || {};
  const form = makeFakeEl("form");
  const compactSel = makeFakeEl("select");
  const homeSel = makeFakeEl("select");
  const targetSel = makeFakeEl("select");
  const resultBox = makeFakeEl("div");
  resultBox.hidden = true; // server-rendered markup ships the result box hidden
  if (opts.resultRect) {
    resultBox.getBoundingClientRect = function () {
      return typeof opts.resultRect === "function" ? opts.resultRect() : opts.resultRect;
    };
  }
  const initialHint = makeFakeEl("p");
  const hintEl = makeFakeEl("p");
  const homeLabel = makeFakeEl("label");
  const nlcField = makeFakeEl("div");
  const nlcSel = makeFakeEl("select");
  const resetBtn = makeFakeEl("button");
  compactSel.value = opts.compact || "";
  homeSel.value = opts.home || "";
  targetSel.value = opts.target || "";
  nlcSel.value = opts.nlcLicense || "";
  const wrapper = makeFakeEl("div");
  const row = makeFakeEl("div");
  const formInner = makeFakeEl("div");
  wrapper.parentNode = row;
  row.parentNode = formInner;
  formInner.appendChild(row);
  wrapper.appendChild(homeSel);
  const selMap = {};
  selMap["[data-checker-compact]"] = compactSel;
  selMap["[data-checker-home]"] = homeSel;
  selMap["[data-checker-target]"] = targetSel;
  selMap["[data-checker-result]"] = resultBox;
  selMap["[data-checker-hint]"] = initialHint;
  selMap["[data-checker-home-hint]"] = hintEl;
  selMap["[data-checker-home-label]"] = homeLabel;
  selMap["[data-checker-nlc-license]"] = nlcField;
  selMap["[data-checker-nlc-license-select]"] = nlcSel;
  selMap["[data-checker-reset]"] = resetBtn;
  const presetButtons = (opts.presets || []).map(function (id) {
    const b = makeFakeEl("button");
    b.setAttribute("data-preset", id);
    return b;
  });
  form.querySelector = function (sel) { return Object.prototype.hasOwnProperty.call(selMap, sel) ? selMap[sel] : null; };
  form.querySelectorAll = function (sel) { return sel === "[data-preset]" ? presetButtons : []; };
  const nativeGetAttr = form.getAttribute.bind(form);
  form.getAttribute = function (k) {
    if (k === "action") return opts.formAction || "/tools/checker/";
    return nativeGetAttr(k);
  };
  const doc = {
    readyState: "loading",
    documentElement: { setAttribute: noop },
    body: makeFakeEl("body"),
    addEventListener: noop,
    createElement: function (tag) { return makeFakeEl(tag); },
    querySelectorAll: function (sel) { return sel === "[data-checker]" ? [form] : []; },
    querySelector: function (sel) {
      if (sel === "[data-checker-jobs]" && opts.jobsCfg) return { textContent: JSON.stringify(opts.jobsCfg) };
      if (opts.obstruction && (sel === ".site-header" || sel === ".page-jump-bar")) {
        var bottom = sel === ".site-header" ? opts.obstruction.headerBottom : opts.obstruction.jumpBottom;
        if (typeof bottom !== "number") return null;
        return {
          getBoundingClientRect: function () {
            var top = sel === ".site-header" ? 0 : (opts.obstruction.headerBottom || 0);
            return { top: top, bottom: bottom, height: bottom - top, left: 0, right: 390, width: 390 };
          }
        };
      }
      return null;
    }
  };
  const historyCalls = [];
  const historyStates = [];
  const scrollCalls = [];
  const winListeners = {};
  const win = {
    innerHeight: typeof opts.innerHeight === "number" ? opts.innerHeight : 844,
    scrollY: typeof opts.scrollY === "number" ? opts.scrollY : 0,
    scrollTo: function () {
      scrollCalls.push(Array.prototype.slice.call(arguments));
      var arg = arguments[0];
      if (typeof arg === "number") win.scrollY = arguments[1];
      else if (arg && typeof arg.top === "number") win.scrollY = arg.top;
    },
    location: {
      search: opts.search || "",
      pathname: opts.pathname || "/tools/checker/",
      hash: opts.hash || "",
      href: "https://compactindex.com" + (opts.pathname || "/tools/checker/") + (opts.search || ""),
      origin: "https://compactindex.com",
      protocol: "https:",
      host: "compactindex.com"
    },
    history: {
      state: Object.prototype.hasOwnProperty.call(opts, "historyState") ? opts.historyState : null,
      replaceState: function (s, t, url) {
        const u = String(url);
        historyCalls.push(u);
        historyStates.push(s);
        const hashIdx = u.indexOf("#");
        const noHash = hashIdx === -1 ? u : u.slice(0, hashIdx);
        win.location.hash = hashIdx === -1 ? "" : u.slice(hashIdx);
        const qIdx = noHash.indexOf("?");
        win.location.search = qIdx === -1 ? "" : noHash.slice(qIdx);
        win.location.pathname = qIdx === -1 ? noHash : noHash.slice(0, qIdx);
      },
      pushState: noop
    },
    addEventListener: function (t, fn) { (winListeners[t] = winListeners[t] || []).push(fn); },
    CompactJobsValidity: validityCore
  };
  const copied = [];
  const nav = {
    clipboard: {
      writeText: function (text) { copied.push(String(text)); return Promise.resolve(); }
    }
  };
  const fetchState = { calls: 0 };
  const fetchImpl = function () {
    fetchState.calls++;
    if (opts.fetchImpl) return opts.fetchImpl();
    return Promise.reject(new Error("offline"));
  };
  const idx = source.lastIndexOf(marker);
  const inst = source.slice(0, idx) + DOM_HOOK + "\n" + source.slice(idx);
  const sandbox = {
    console: console,
    URLSearchParams: URLSearchParams,
    Promise: Promise,
    setTimeout: setTimeout,
    clearTimeout: clearTimeout,
    document: doc,
    window: win,
    navigator: nav,
    fetch: fetchImpl
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext("var __realNow = Date.now; Date.now = function () { return __realNow() + (globalThis.__clockOffset || 0); };", sandbox);
  vm.runInContext(inst, sandbox, { filename: jsPath });
  return {
    api: sandbox.__W2_DOM__,
    els: {
      form: form, compactSel: compactSel, homeSel: homeSel, targetSel: targetSel,
      resultBox: resultBox, initialHint: initialHint, formInner: formInner,
      nlcSel: nlcSel, resetBtn: resetBtn, presets: presetButtons
    },
    historyCalls: historyCalls,
    historyStates: historyStates,
    scrollCalls: scrollCalls,
    copied: copied,
    fetchState: fetchState,
    sandbox: sandbox,
    fireWin: function (t, ev) { (winListeners[t] || []).forEach(function (fn) { fn.call(win, ev || {}); }); }
  };
}
async function flushAsync() {
  for (let i = 0; i < 12; i++) await Promise.resolve();
  await new Promise(function (resolve) { setTimeout(resolve, 5); });
}

async function runWave2DomScenarios() {
  // (a) parameter normalization: uppercase compact, 2-letter code, full state slug.
  const a = createDomSandbox({ search: "?compact=NLC&home=tx&target=california" });
  a.api.initChecker(data);
  w2(a.els.compactSel.value === "nlc", "dom_param_compact_lowercased", a.els.compactSel.value);
  w2(a.els.homeSel.value === "TX", "dom_param_home_code_uppercased", a.els.homeSel.value);
  w2(a.els.targetSel.value === "CA", "dom_param_target_full_slug", a.els.targetSel.value);
  w2(/result-verdict/.test(a.els.resultBox.innerHTML) && a.els.resultBox.getAttribute("data-result-type") !== "idle", "dom_param_autoruns_result", a.els.resultBox.getAttribute("data-result-type"));
  const lastUrl = a.historyCalls.length ? a.historyCalls[a.historyCalls.length - 1] : "";
  w2(lastUrl === "/tools/checker/?compact=nlc&home=TX&target=CA", "dom_param_canonical_replace_state", lastUrl);
  const beforeSwapHtml = a.els.resultBox.innerHTML;
  const swapBtn = findFakeByAttr(a.els.formInner, "data-checker-swap");
  const copyBtn = findFakeByAttr(a.els.formInner, "data-checker-copy");
  const copyStatus = findFakeByAttr(a.els.formInner, "data-checker-copy-status");
  w2(!!swapBtn && !!copyBtn && !!copyStatus, "dom_tools_rendered");
  if (swapBtn) swapBtn.dispatch("click");
  w2(a.els.homeSel.value === "CA" && a.els.targetSel.value === "TX", "dom_swap_states_swaps_values", a.els.homeSel.value + ">" + a.els.targetSel.value);
  w2(a.els.resultBox.innerHTML !== beforeSwapHtml && /result-verdict/.test(a.els.resultBox.innerHTML), "dom_swap_rerenders_result");
  if (copyBtn) copyBtn.dispatch("click");
  await flushAsync();
  w2(a.copied[0] === "https://compactindex.com/tools/checker/?compact=nlc&home=CA&target=TX", "dom_copy_link_canonical_url", a.copied[0]);
  w2(copyStatus && copyStatus.textContent === "Link copied", "dom_copy_link_status", copyStatus && copyStatus.textContent);
  w2(swapBtn && swapBtn.disabled === false, "dom_swap_enabled_when_states_present");

  // Wave 2 rework: copyStatus is cleared by swap, option change and reset.
  if (swapBtn) swapBtn.dispatch("click");
  w2(a.els.homeSel.value === "TX" && a.els.targetSel.value === "CA", "dom_swap_back_values", a.els.homeSel.value + ">" + a.els.targetSel.value);
  w2(copyStatus && copyStatus.textContent === "", "dom_copy_status_cleared_on_swap", copyStatus && copyStatus.textContent);
  if (copyBtn) copyBtn.dispatch("click");
  await flushAsync();
  w2(copyStatus && copyStatus.textContent === "Link copied", "dom_copy_status_restored");
  a.els.homeSel.value = "FL";
  a.els.homeSel.dispatch("change");
  w2(copyStatus && copyStatus.textContent === "", "dom_copy_status_cleared_on_option_change", copyStatus && copyStatus.textContent);
  if (copyBtn) copyBtn.dispatch("click");
  await flushAsync();
  w2(copyStatus && copyStatus.textContent === "Link copied", "dom_copy_status_restored_before_reset");
  a.els.resetBtn.dispatch("click");
  w2(copyStatus && copyStatus.textContent === "", "dom_copy_status_cleared_on_reset", copyStatus && copyStatus.textContent);
  w2(a.els.homeSel.value === "" && a.els.targetSel.value === "" && a.els.compactSel.value === "", "dom_reset_clears_selections");
  w2(swapBtn && swapBtn.disabled === true, "dom_swap_disabled_after_reset", swapBtn && String(swapBtn.disabled));

  // (b) clean URL with preselected DOM values keeps them and runs.
  const b = createDomSandbox({ search: "", compact: "nlc", home: "TX", target: "CA" });
  b.api.initChecker(data);
  w2(b.els.compactSel.value === "nlc" && b.els.homeSel.value === "TX" && b.els.targetSel.value === "CA", "dom_clean_url_preserves_preselected_values", b.els.compactSel.value + ":" + b.els.homeSel.value + ">" + b.els.targetSel.value);
  w2(/result-verdict/.test(b.els.resultBox.innerHTML) && b.els.initialHint.hidden === true, "dom_clean_url_preselected_autoruns");

  // (c) clean URL without selections shows the initial hint, no result.
  const c = createDomSandbox({ search: "" });
  c.api.initChecker(data);
  w2(c.els.compactSel.value === "" && c.els.homeSel.value === "" && c.els.targetSel.value === "", "dom_clean_url_empty_stays_empty");
  w2(c.els.resultBox.hidden === true && c.els.resultBox.innerHTML === "" && c.els.initialHint.hidden === false, "dom_clean_url_empty_shows_hint");
  const cSwap = findFakeByAttr(c.els.formInner, "data-checker-swap");
  w2(cSwap && cSwap.disabled === true, "dom_swap_disabled_when_home_and_target_empty", cSwap && String(cSwap.disabled));

  // (b2) init must not wipe a preselected NLC license select before applyLocation.
  const b2 = createDomSandbox({ search: "", compact: "nlc", home: "TX", target: "FL", nlcLicense: "multistate" });
  b2.api.initChecker(data);
  w2(b2.els.nlcSel.value === "multistate", "dom_init_preserves_preselected_nlc_license", b2.els.nlcSel.value);
  w2(/result-verdict/.test(b2.els.resultBox.innerHTML), "dom_clean_url_preselected_nlc_autoruns");

  // (f) running the checker on the home page ("/") must not rewrite the
  // pathname to /tools/checker/, and must keep the hash + history state.
  const homeState = { rnScroll: 42 };
  const f = createDomSandbox({
    pathname: "/", hash: "#how-it-works", historyState: homeState,
    search: "?compact=NLC&home=texas&target=california"
  });
  f.api.initChecker(data);
  const fLastUrl = f.historyCalls.length ? f.historyCalls[f.historyCalls.length - 1] : "";
  w2(fLastUrl === "/?compact=nlc&home=TX&target=CA#how-it-works", "dom_home_pathname_and_hash_preserved", fLastUrl);
  w2(f.sandbox.window.location.pathname === "/", "dom_home_pathname_not_rewritten_to_checker", f.sandbox.window.location.pathname);
  w2(f.sandbox.window.location.hash === "#how-it-works", "dom_home_hash_kept", f.sandbox.window.location.hash);
  w2(f.historyStates.length > 0 && f.historyStates[f.historyStates.length - 1] === homeState, "dom_home_history_state_preserved");
  // Subsequent changes on the home page keep pathname "/" + hash.
  f.els.targetSel.value = "FL";
  f.els.targetSel.dispatch("change");
  const fNextUrl = f.historyCalls[f.historyCalls.length - 1];
  w2(fNextUrl === "/?compact=nlc&home=TX&target=FL#how-it-works", "dom_home_change_keeps_pathname_and_hash", fNextUrl);
  w2(f.sandbox.window.location.pathname === "/", "dom_home_change_pathname_unchanged", f.sandbox.window.location.pathname);
  // Copy link still shares the canonical /tools/checker/ URL.
  const fCopy = findFakeByAttr(f.els.formInner, "data-checker-copy");
  if (fCopy) fCopy.dispatch("click");
  await flushAsync();
  w2(f.copied[0] === "https://compactindex.com/tools/checker/?compact=nlc&home=TX&target=FL", "dom_home_copy_link_uses_canonical_checker_path", f.copied[0]);
  // Clean home URL with preselected values also stays on "/".
  const f2 = createDomSandbox({ pathname: "/", hash: "#rn-examples", historyState: { keep: true }, search: "", compact: "nlc", home: "TX", target: "CA" });
  f2.api.initChecker(data);
  const f2Url = f2.historyCalls.length ? f2.historyCalls[f2.historyCalls.length - 1] : "";
  w2(f2Url === "/?compact=nlc&home=TX&target=CA#rn-examples", "dom_home_clean_url_keeps_pathname_and_hash", f2Url);
  w2(f2.sandbox.window.location.pathname === "/", "dom_home_clean_url_pathname_unchanged", f2.sandbox.window.location.pathname);

  // (g) Social Work "N states" is read from compact.counts.implementing.
  {
    const swCompact = data.compacts.filter(function (x) { return x.slug === "social-work"; })[0];
    const swImp = data.records.filter(function (r) { return r.compact_slug === "social-work" && r.status === "implementing"; });
    const swH = lookup("social-work", swImp[0].state_code);
    const swT = lookup("social-work", swImp[1].state_code);
    const dynCount = (swCompact.counts && swCompact.counts.implementing) || 35;
    const realRes = T.buildResult(swCompact, swH, swT);
    const clone = Object.assign({}, swCompact, { counts: Object.assign({}, swCompact.counts, { implementing: 37 }) });
    const cloneRes = T.buildResult(clone, swH, swT);
    const noCounts = Object.assign({}, swCompact, { counts: null });
    const fallbackRes = T.buildResult(noCounts, swH, swT);
    w2(realRes.copy.indexOf("among the " + dynCount + " states") !== -1, "dom_social_work_count_uses_compact_counts", realRes.copy);
    w2(cloneRes.copy.indexOf("among the 37 states") !== -1, "dom_social_work_count_is_dynamic", cloneRes.copy);
    w2(fallbackRes.copy.indexOf("among the 35 states") !== -1, "dom_social_work_count_fallback_35", fallbackRes.copy);
    w2(source.indexOf('" is among the 35 states') === -1 && source.indexOf("is among the 35 states that have enacted") === -1, "dom_social_work_no_hardcoded_35_in_source");
  }
  w2(source.indexOf("appendResultHtml") === -1, "dead_append_result_html_removed");

  // (d) NLC license note is suppressed for same_state, kept for cross-state yes.
  const nlcCompact = compacts.filter(function (x) { return x.slug === "nlc"; })[0];
  const tx = lookup("nlc", "TX");
  const fl = lookup("nlc", "FL");
  const ssBox = makeContainer();
  const ssResult = b.api.buildResult(nlcCompact, tx, tx);
  b.api.renderResult(ssBox, ssResult, nlcCompact, tx, tx, "multistate");
  w2(ssResult.type === "same_state" && ssBox.innerHTML.indexOf("result-nlc-license") === -1, "dom_nlc_note_same_state_suppressed");
  const yesBox = makeContainer();
  const yesResult = b.api.buildResult(nlcCompact, tx, fl);
  b.api.renderResult(yesBox, yesResult, nlcCompact, tx, fl, "multistate");
  w2(yesResult.type === "yes" && /result-nlc-license/.test(yesBox.innerHTML), "dom_nlc_note_yes_present");

  // (e) /api/jobs/remote-rn probe cache: one fetch within 60s, refetch after expiry.
  const p = createDomSandbox({
    search: "",
    fetchImpl: function () {
      return Promise.resolve({
        status: 200,
        ok: true,
        json: function () { return Promise.resolve(livePayload([liveJob()])); }
      });
    }
  });
  const probeCfg = { mode: "live", page: "/jobs/remote-rn/", api: "/api/jobs/remote-rn", timeoutMs: 10000, ttlHours: 48 };
  let av1 = null, av2 = null, av3 = null;
  p.api.jobsAvailable(probeCfg, function (v) { av1 = v; });
  await flushAsync();
  w2(av1 === true && p.fetchState.calls === 1, "dom_probe_first_call_fetches", "av=" + av1 + " calls=" + p.fetchState.calls);
  p.api.jobsAvailable(probeCfg, function (v) { av2 = v; });
  await flushAsync();
  w2(av2 === true && p.fetchState.calls === 1, "dom_probe_second_call_cached", "av=" + av2 + " calls=" + p.fetchState.calls);
  p.sandbox.__clockOffset = 61000;
  p.api.jobsAvailable(probeCfg, function (v) { av3 = v; });
  await flushAsync();
  w2(av3 === true && p.fetchState.calls === 2, "dom_probe_refetches_after_ttl", "av=" + av3 + " calls=" + p.fetchState.calls);

  // (h) Wave 2 #05: result scroll clears both sticky bars, no-op when visible.
  {
    const rect = { top: 38, bottom: 320 };
    const h = createDomSandbox({
      search: "?compact=nlc&home=TX&target=CA",
      pathname: "/tools/checker/",
      innerHeight: 844,
      scrollY: 200,
      resultRect: function () { return rect; },
      obstruction: { headerBottom: 58, jumpBottom: 103 }
    });
    h.api.initChecker(data);
    h.scrollCalls.length = 0;
    rect.top = 38; rect.bottom = 320;
    h.els.targetSel.value = "FL";
    h.els.targetSel.dispatch("change");
    const first = h.scrollCalls.length ? h.scrollCalls[h.scrollCalls.length - 1] : null;
    const firstTop = first ? (typeof first[0] === "object" ? (first[0] && first[0].top) : first[1]) : null;
    // 200 + 38 - 116 = 122; the 116px floor clears the 103px two-bar stack.
    w2(firstTop === 122, "dom_scroll_moves_obscured_result_below_sticky_bars", "top=" + firstTop);
    h.scrollCalls.length = 0;
    rect.top = 120; rect.bottom = 420;
    h.els.targetSel.value = "CA";
    h.els.targetSel.dispatch("change");
    w2(h.scrollCalls.length === 0, "dom_scroll_noop_when_result_fully_visible", "calls=" + h.scrollCalls.length);
    h.scrollCalls.length = 0;
    h.sandbox.window.scrollY = 200;
    rect.top = 400; rect.bottom = 900;
    h.els.targetSel.value = "FL";
    h.els.targetSel.dispatch("change");
    const second = h.scrollCalls.length ? h.scrollCalls[h.scrollCalls.length - 1] : null;
    const secondTop = second ? (typeof second[0] === "object" ? (second[0] && second[0].top) : second[1]) : null;
    w2(secondTop === 484, "dom_scroll_aligns_result_below_viewport_bottom", "top=" + secondTop);
  }

  // (i) Wave 2 #06: clearing selections removes stale URL params; refresh never revives the verdict.
  {
    const t = createDomSandbox({ search: "?compact=nlc&home=TX&target=CA" });
    t.api.initChecker(data);
    t.els.targetSel.value = "";
    t.els.targetSel.dispatch("change");
    w2(t.els.resultBox.hidden === true && t.sandbox.window.location.search === "?compact=nlc&home=TX",
      "dom_clear_target_cleans_stale_url_and_hides_result", "search=" + t.sandbox.window.location.search);
    const reloaded = createDomSandbox({ search: t.sandbox.window.location.search });
    reloaded.api.initChecker(data);
    w2(reloaded.els.resultBox.hidden === true && !/result-verdict/.test(reloaded.els.resultBox.innerHTML),
      "dom_cleared_target_reload_does_not_revive_result", "hidden=" + reloaded.els.resultBox.hidden);

    const h2 = createDomSandbox({ search: "?compact=nlc&home=TX&target=CA" });
    h2.api.initChecker(data);
    h2.els.homeSel.value = "";
    h2.els.homeSel.dispatch("change");
    const h2Search = h2.sandbox.window.location.search;
    const h2Reload = createDomSandbox({ search: h2Search });
    h2Reload.api.initChecker(data);
    w2(h2Search === "?compact=nlc&target=CA" && h2Reload.els.resultBox.getAttribute("data-result-type") === "idle" &&
      /One more state needed/.test(h2Reload.els.resultBox.innerHTML) && !/from Texas to California/.test(h2Reload.els.resultBox.innerHTML),
      "dom_clear_home_keeps_partial_link_without_old_verdict", "search=" + h2Search);

    const c2 = createDomSandbox({ search: "?compact=nlc&home=TX&target=CA" });
    c2.api.initChecker(data);
    c2.els.compactSel.value = "";
    c2.els.compactSel.dispatch("change");
    w2(c2.sandbox.window.location.search === "", "dom_clear_compact_removes_all_query_params", "search=" + c2.sandbox.window.location.search);

    const deep = createDomSandbox({ search: "?compact=nlc&target=CA" });
    deep.api.initChecker(data);
    w2(deep.els.compactSel.value === "nlc" && deep.els.targetSel.value === "CA" && /One more state needed/.test(deep.els.resultBox.innerHTML),
      "dom_partial_deep_link_target_only_preserved", deep.els.resultBox.innerHTML.slice(0, 90));
  }

  // (j) Wave 2 #07: NLC license answer resets when the home state changes or states swap.
  {
    const s = createDomSandbox({ search: "?compact=nlc&home=TX&target=FL" });
    s.api.initChecker(data);
    s.els.nlcSel.value = "single_state";
    s.els.nlcSel.dispatch("change");
    w2(s.els.nlcSel.value === "single_state" && /result-nlc-license/.test(s.els.resultBox.innerHTML),
      "dom_nlc_single_state_note_shown", "nlc=" + s.els.nlcSel.value);
    const swap = findFakeByAttr(s.els.formInner, "data-checker-swap");
    if (swap) swap.dispatch("click");
    const expected = s.api.buildResult(nlcCompact, lookup("nlc", "FL"), lookup("nlc", "TX"));
    const swapOk = !!swap && s.els.homeSel.value === "FL" && s.els.targetSel.value === "TX" &&
      s.els.nlcSel.value === "" && s.els.resultBox.innerHTML.indexOf(expected.verdict) !== -1 &&
      !/result-nlc-license/.test(s.els.resultBox.innerHTML);
    w2(swapOk, "dom_swap_resets_nlc_license_and_uses_new_home_state",
      "nlc=" + s.els.nlcSel.value + " home=" + s.els.homeSel.value + " target=" + s.els.targetSel.value);

    s.els.nlcSel.value = "single_state";
    s.els.nlcSel.dispatch("change");
    s.els.homeSel.value = "CA";
    s.els.homeSel.dispatch("change");
    const homeChangeOk = s.els.nlcSel.value === "" && s.els.homeSel.value === "CA" &&
      /California/.test(s.els.resultBox.innerHTML) && !/result-nlc-license/.test(s.els.resultBox.innerHTML);
    w2(homeChangeOk, "dom_home_change_resets_nlc_license", "nlc=" + s.els.nlcSel.value);
  }

  // (k) P2-04: partial ?compact=X&target=Y prefill evaluates as soon as the
  // third field is chosen, never evaluates incomplete selections, cleans URL
  // params on clear, restores on back/forward and clears preset pressed state.
  {
    const p = createDomSandbox({ search: "?compact=nlc&target=CA", presets: ["tx-ca-nursing"] });
    p.api.initChecker(data);
    const initialOk = p.els.compactSel.value === "nlc" && p.els.targetSel.value === "CA" &&
      p.els.homeSel.value === "" && /One more state needed/.test(p.els.resultBox.innerHTML) &&
      p.els.resultBox.getAttribute("data-result-type") === "idle" && p.els.form.dataset.touched !== "true";
    w2(initialOk, "p204_partial_prefill_waits_without_false_result",
      "home=" + p.els.homeSel.value + " touched=" + p.els.form.dataset.touched);

    // Choosing the missing home state completes the triplet: evaluate at once,
    // update the URL with all three params, mark the form touched.
    p.els.homeSel.value = "TX";
    p.els.homeSel.dispatch("change");
    const completedSearch = p.sandbox.window.location.search;
    const completedOk = /result-verdict/.test(p.els.resultBox.innerHTML) &&
      p.els.resultBox.getAttribute("data-result-type") !== "idle" &&
      /does not authorize practice in California/.test(p.els.resultBox.innerHTML) &&
      p.els.form.dataset.touched === "true" &&
      completedSearch === "?compact=nlc&home=TX&target=CA" &&
      p.historyCalls[p.historyCalls.length - 1] === "/tools/checker/?compact=nlc&home=TX&target=CA";
    w2(completedOk, "p204_completing_home_autoruns_updates_url_and_touched",
      "type=" + p.els.resultBox.getAttribute("data-result-type") + " search=" + completedSearch + " touched=" + p.els.form.dataset.touched);

    // Back/forward (popstate) restores each state: back to the partial link,
    // forward to the completed verdict.
    p.sandbox.window.location.search = "?compact=nlc&target=CA";
    p.fireWin("popstate", { state: null });
    const backOk = p.els.compactSel.value === "nlc" && p.els.targetSel.value === "CA" &&
      p.els.homeSel.value === "" && /One more state needed/.test(p.els.resultBox.innerHTML) &&
      p.els.resultBox.getAttribute("data-result-type") === "idle";
    w2(backOk, "p204_back_restores_partial_prefill_state",
      "home=" + p.els.homeSel.value + " search=" + p.sandbox.window.location.search);
    p.sandbox.window.location.search = "?compact=nlc&home=TX&target=CA";
    p.fireWin("popstate", { state: null });
    const fwdOk = p.els.homeSel.value === "TX" && /result-verdict/.test(p.els.resultBox.innerHTML) &&
      p.els.resultBox.getAttribute("data-result-type") !== "idle" &&
      /does not authorize practice in California/.test(p.els.resultBox.innerHTML);
    w2(fwdOk, "p204_forward_restores_completed_result", "home=" + p.els.homeSel.value);

    // A preset click then a state change clears the preset pressed state.
    if (p.els.presets.length) p.els.presets[0].dispatch("click");
    const presetOn = p.els.presets.length ? p.els.presets[0].getAttribute("aria-pressed") === "true" : false;
    p.els.targetSel.value = "FL";
    p.els.targetSel.dispatch("change");
    const presetCleared = p.els.presets.length && p.els.presets[0].getAttribute("aria-pressed") === "false" &&
      p.sandbox.window.location.search === "?compact=nlc&home=TX&target=FL";
    w2(presetOn && presetCleared, "p204_state_change_clears_preset_pressed_state",
      "pressed=" + (p.els.presets.length ? p.els.presets[0].getAttribute("aria-pressed") : "no-btn") + " search=" + p.sandbox.window.location.search);

    // Clearing a state removes its URL param and hides the stale verdict.
    p.els.targetSel.value = "";
    p.els.targetSel.dispatch("change");
    const clearOk = p.els.resultBox.hidden === true && !/result-verdict/.test(p.els.resultBox.innerHTML) &&
      p.sandbox.window.location.search === "?compact=nlc&home=TX";
    w2(clearOk, "p204_clearing_state_removes_url_param_and_hides_result",
      "search=" + p.sandbox.window.location.search + " hidden=" + p.els.resultBox.hidden);

    // Incomplete selections still never auto-calculate.
    const q = createDomSandbox({ search: "?compact=nlc" });
    q.api.initChecker(data);
    q.els.homeSel.value = "TX";
    q.els.homeSel.dispatch("change");
    const incompleteOk = q.els.resultBox.hidden === true && q.els.resultBox.getAttribute("data-result-type") === "idle" &&
      q.els.resultBox.innerHTML === "" && q.sandbox.window.location.search === "?compact=nlc" && q.els.form.dataset.touched !== "true";
    w2(incompleteOk, "p204_incomplete_selection_never_autoruns",
      "hidden=" + q.els.resultBox.hidden + " search=" + q.sandbox.window.location.search + " touched=" + q.els.form.dataset.touched);
  }
}

(async function main() {
  await runSample();
  await runLive();
  await runWave2DomScenarios();
  const jobSummary = summarizeJobStats();
  if (jobSummary.duplicate_entries || jobSummary.bad_hrefs || jobSummary.empty_hrefs || jobSummary.bad_domains ||
      jobSummary.label_mismatches || jobSummary.copy_violations || jobSummary.policy_anchor_mismatches ||
      jobSummary.stray_anchors || jobSummary.unexpected_entries || jobSummary.missing_entries) {
    fail("jobs_summary_not_clean", JSON.stringify({
      duplicate: jobSummary.duplicate_entries, bad_hrefs: jobSummary.bad_hrefs, empty_hrefs: jobSummary.empty_hrefs,
      bad_domains: jobSummary.bad_domains, label: jobSummary.label_mismatches, copy: jobSummary.copy_violations,
      policy: jobSummary.policy_anchor_mismatches, stray: jobSummary.stray_anchors,
      unexpected: jobSummary.unexpected_entries, missing: jobSummary.missing_entries
    }));
  }
  if (jobSummary.sample_mismatches || jobSummary.live_mismatches) fail("jobs_entry_count_mismatch_summary", JSON.stringify({ sample: jobSummary.sample_mismatches, live: jobSummary.live_mismatches }));

  const report = {
    mode: mode,
    checker_js: jsPath,
    checker_json: dataPath,
    as_of: data.as_of,
    harness: {
      anchor_parser: "structural",
      quoting_styles_supported: ["double", "single", "unquoted"],
      attribute_order: "any",
      jobs_modes_tested: ["off", "sample", "live"],
      live_states_tested: LIVE_STATES.length
    },
    totals: {
      combinations: total,
      same_state: sameState,
      cross_state: cross,
      compacts: compacts.length,
      states: states.length,
      yes: crossTypeCounts.yes,
      no: crossTypeCounts.no,
      not_yet: crossTypeCounts["not-yet"]
    },
    same_state_type_counts: sameStateTypeCounts,
    cross_type_counts: crossTypeCounts,
    duplicate_urls: {
      results_with_duplicate_links: duplicateResultCount,
      extra_duplicate_links: duplicateExtraLinks,
      same_state_results_with_duplicate_links: sameStateDupResults,
      same_state_extra_duplicate_links: sameStateDupExtra,
      cross_state_results_with_duplicate_links: crossDupResults,
      cross_state_extra_duplicate_links: crossDupExtra
    },
    ca_path_selector: {
      cases_checked: caPathSelectorCases,
      expected_cases: 100,
      cases_by_compact: caPathSelectorByCompact,
      wrong_primary: caPathSelectorWrongPrimary,
      wrong_label: caPathSelectorWrongLabel,
      pdf_links: caPathSelectorPdfLinks,
      cross_profession_links: caPathSelectorCrossProfession,
      expected_entries: CA_PATH_SELECTOR_EXPECT
    },
    link_hygiene: {
      empty_or_missing_links: emptyLinkCount,
      undefined_or_null_links: undefinedLinkCount,
      undefined_or_null_html: undefinedHtmlCount,
      rendered_anchor_count: renderedAnchors
    },
    direction: {
      tx_home_cases: txHomeCases,
      tx_home_wrong_board_links: txHomeWrongLinkCount,
      into_tx_cases: intoTxCases,
      into_tx_missing_limit: intoTxMissingLimit,
      into_tx_missing_target_entry: intoTxMissingTargetEntry,
      target_entry_checked: targetEntryChecked,
      target_entry_first_mismatch: targetEntryFirstMismatch,
      reversal_violations: reversalViolations
    },
    yes_results: {
      with_eligibility_note: yesWithEligibilityNote,
      without_eligibility_note: yesWithoutEligibilityNote
    },
    baseline: baselineReport,
    jobs_entries: jobSummary,
    scenario_checks: scenarioChecks,
    wave2_checks: wave2Checks,
    scenarios: scenarioKeys,
    failure_counts: failureCounts,
    failure_samples: failures,
    pass: failures.length === 0
  };
  fs.writeFileSync(outPath, JSON.stringify(report, null, 2), "utf8");
  console.log(JSON.stringify({
    mode: mode,
    pass: report.pass,
    combinations: total,
    same_state: sameState,
    cross_state: cross,
    yes: crossTypeCounts.yes,
    no: crossTypeCounts.no,
    not_yet: crossTypeCounts["not-yet"],
    duplicate_results: duplicateResultCount,
    duplicate_extra_links: duplicateExtraLinks,
    duplicate_same_state: sameStateDupResults,
    duplicate_cross_state: crossDupResults,
    ca_path_selector_cases: caPathSelectorCases,
    ca_path_selector_wrong_primary: caPathSelectorWrongPrimary,
    ca_path_selector_pdf_links: caPathSelectorPdfLinks,
    ca_path_selector_cross_profession: caPathSelectorCrossProfession,
    tx_home_wrong_links: txHomeWrongLinkCount,
    into_tx_missing_limit: intoTxMissingLimit,
    target_entry_mismatch: targetEntryFirstMismatch,
    reversal_violations: reversalViolations,
    baseline_unexpected_changes: baselineReport ? baselineReport.unexpected_changes : null,
    baseline_intentional_changes: baselineReport ? baselineReport.intentional_changes : null,
    baseline_policy_conclusion_diffs: baselineReport ? baselineReport.conclusion_diffs : null,
    baseline_original_link_diffs: baselineReport ? baselineReport.original_link_diffs : null,
    wave2_checks: wave2Checks.length,
    wave2_checks_failed: wave2Checks.filter(function (x) { return !x.pass; }).map(function (x) { return x.name; }),
    jobs_sample_entries: jobSummary.sample_actual_entries,
    jobs_live_states: jobSummary.live_states_tested,
    jobs_mismatches: jobSummary.sample_mismatches + jobSummary.live_mismatches,
    failure_counts: failureCounts
  }, null, 2));
  if (!report.pass) process.exit(1);
})().catch(function (err) {
  console.error("HARNESS ERROR", err && err.stack ? err.stack : err);
  process.exit(2);
});
