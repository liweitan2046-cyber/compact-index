/* Production checker.js regression harness.
 * Loads the shipped checker.js (not a reimplementation), injects a read-only
 * test hook before the closing IIFE, and runs the full 6 x 51 x 51 matrix
 * against the generated checker.json.
 *
 * Usage: node tools/checker_regression.js <checker.js> <checker.json> <out.json> [current|baseline]
 */
"use strict";

const fs = require("fs");
const vm = require("vm");

const jsPath = process.argv[2];
const dataPath = process.argv[3];
const outPath = process.argv[4];
const mode = process.argv[5] || "current";

if (!jsPath || !dataPath || !outPath) {
  console.error("Usage: node tools/checker_regression.js <checker.js> <checker.json> <out.json> [current|baseline]");
  process.exit(2);
}

const source = fs.readFileSync(jsPath, "utf8");
const data = JSON.parse(fs.readFileSync(dataPath, "utf8"));

const hook = `
globalThis.__CHECKER_TEST__ = {
  buildResult: buildResult,
  renderResult: renderResult,
  dedupeLinks: typeof dedupeLinks === "function" ? dedupeLinks : null,
  ELIGIBILITY_NOTE: typeof ELIGIBILITY_NOTE !== "undefined" ? ELIGIBILITY_NOTE : null,
  isNoEndorsementRoute: typeof isNoEndorsementRoute === "function" ? isNoEndorsementRoute : null
};
`;
const marker = "})();";
const idx = source.lastIndexOf(marker);
if (idx === -1) {
  console.error("Cannot find closing IIFE marker in checker.js");
  process.exit(2);
}
const instrumented = source.slice(0, idx) + hook + "\n" + source.slice(idx);

const noop = function () {};
const sandbox = {
  console: console,
  URLSearchParams: URLSearchParams,
  document: {
    readyState: "complete",
    documentElement: { setAttribute: noop },
    addEventListener: noop,
    querySelectorAll: function () { return []; },
    querySelector: function () { return null; }
  },
  window: { location: { search: "", href: "" } },
  fetch: function () { return Promise.reject(new Error("offline test harness")); }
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
    setAttribute: function (k, v) { this.attrs[k] = v; }
  };
}

const failures = [];
function fail(code, detail) {
  if (failures.length < 50) failures.push({ code: code, detail: detail });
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

// Hardcoded expectations for the two California BBS application path
// comparison entries. These are deliberately independent of the URL under
// test in checker.json: if the data is reverted to a single-path PDF, the
// assertions below fail.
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
const container = makeContainer();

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
      links.forEach(function (link, i) {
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

      // Render the production template into a stub container and inspect output.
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
        const anchors = box.innerHTML.match(/<a href="/g);
        const anchorCount = anchors ? anchors.length : 0;
        renderedAnchors += anchorCount;
        const uniqueHrefs = Object.keys(seen).length;
        if (anchorCount !== uniqueHrefs) fail("render_anchor_mismatch", where + " :: " + anchorCount + " vs " + uniqueHrefs);
      }

      if (home.code === target.code) {
        sameState++;
        sameStateTypeCounts[result.type] = (sameStateTypeCounts[result.type] || 0) + 1;
        if (result.type !== "same_state") fail("same_state_wrong_type", where + " :: " + result.type);
        if (/may be available|available from/i.test(result.verdict)) fail("same_state_affirmative", where);
        continue;
      }

      cross++;
      if (result.type === "same_state") fail("cross_same_state", where);
      crossTypeCounts[result.type] = (crossTypeCounts[result.type] || 0) + 1;

      // California BBS path comparison entries: 50 out-of-state homes into CA
      // for each of counseling (LPCC) and social work (LCSW). Primary link must
      // be the official path comparison page, never a single-path PDF, and the
      // two professions must not link to each other's entry.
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

      // Target-state focus: the first action link must be the target's verified
      // official entry when one exists, otherwise the target state detail page.
      targetEntryChecked++;
      const expectedFirst = (t.route_type && t.endorsement_url)
        ? t.endorsement_url
        : "/compacts/" + compact.slug + "/" + t.state_slug + "/";
      const firstHref = links.length ? links[0].href : "";
      if (firstHref !== expectedFirst) {
        targetEntryFirstMismatch++;
        fail("target_entry_not_first", where + " :: " + firstHref + " expected " + expectedFirst);
      }

      // Home state explicitly does not offer endorsement (Texas LPC counseling):
      // no link may point at the home-state board; every action targets the target.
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

      // Any state into Texas counseling: destination no-endorsement notice and BHEC entry.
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

      // Home-state board must never be offered as the target-state entry.
      if (h.route_type && h.endorsement_url && t.route_type && t.endorsement_url && h.endorsement_url !== t.endorsement_url) {
        if (result.type === "no" && links.length && links[0].href === h.endorsement_url) {
          reversalViolations++;
          fail("home_board_as_target_entry", where);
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
    }
  }
}

// Scenario assertions (explicit, independent of loop invariants).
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

expect(s["imlc:TX>NM"] && s["imlc:TX>NM"].type === "not-yet", "imlc_tx_nm_not_yet");
expect(s["imlc:TX>NM"] && /New Mexico has enacted IMLC, but is not yet issuing/.test(s["imlc:TX>NM"].verdict), "imlc_tx_nm_status");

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

// Global California path selector assertions (independent of data URL under test).
expect(caPathSelectorCases === 100, "ca_path_selector_cases_100", "cases=" + caPathSelectorCases);
expect(caPathSelectorByCompact["counseling"] === 50, "ca_path_selector_counseling_50", "cases=" + caPathSelectorByCompact["counseling"]);
expect(caPathSelectorByCompact["social-work"] === 50, "ca_path_selector_social_work_50", "cases=" + caPathSelectorByCompact["social-work"]);
expect(caPathSelectorWrongPrimary === 0, "ca_path_selector_wrong_primary_zero", "count=" + caPathSelectorWrongPrimary);
expect(caPathSelectorWrongLabel === 0, "ca_path_selector_wrong_label_zero", "count=" + caPathSelectorWrongLabel);
expect(caPathSelectorPdfLinks === 0, "ca_path_selector_pdf_links_zero", "count=" + caPathSelectorPdfLinks);
expect(caPathSelectorCrossProfession === 0, "ca_path_selector_cross_profession_zero", "count=" + caPathSelectorCrossProfession);
expect(sameStateDupResults === 0, "same_state_duplicates_zero", "count=" + sameStateDupResults);
expect(crossDupResults === 0, "cross_state_duplicates_zero", "count=" + crossDupResults);

const report = {
  mode: mode,
  checker_js: jsPath,
  checker_json: dataPath,
  as_of: data.as_of,
  totals: {
    combinations: total,
    same_state: sameState,
    cross_state: cross,
    compacts: compacts.length,
    states: states.length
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
  scenario_checks: scenarioChecks,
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
  cross_types: crossTypeCounts,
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
  failure_counts: failureCounts
}, null, 2));
if (!report.pass) process.exit(1);
