/* CompactIndex /jobs/remote-rn/ comparison page client (M2.2).
 *
 * One script serves both jobs modes:
 *   - live:   fetches the same-origin M5.1.1 public API through the shared
 *             validity/timeout core (jobs-validity.js), re-validates every job
 *             against the browser clock, removes expired roles automatically,
 *             refreshes every 5 minutes and on focus/visibility/pageshow/online.
 *   - sample: renders the embedded dated research examples; no network.
 *
 * Pure classification / filtering / sorting / query helpers are exported on
 * window.CompactRnJobs (and module.exports) so the Node harness can test the
 * filter matrix without a browser. All job content is rendered with
 * createElement/textContent — never innerHTML.
 */
(function (root) {
  "use strict";

  var MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  var MONTHS_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  var ALL_STATE_CODES = ["AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY"];

  var LICENSE_LABELS = {
    required: "Compact required",
    accepted: "Compact accepted",
    preferred: "Compact preferred",
    not_accepted: "Compact not accepted",
    unclear: "Compact not stated",
    conflict: "Verify with employer (conflicting wording)"
  };
  var LICENSE_ORDER = ["required", "accepted", "preferred", "not_accepted", "unclear", "conflict"];
  var JOB_RULE_LABELS = {
    required: "Compact license required",
    accepted: "Compact license accepted",
    preferred: "Compact license preferred",
    not_accepted: "Compact license not accepted",
    unclear: "Compact status not stated — confirm with employer",
    conflict: "License wording conflicts \u2014 verify with employer"
  };
  var PREFERRED_NOTE = "Compact preferred (not required)";
  // Three distinct "unclear" license situations (identical strings in
  // tools/jobs/edge_render.js and site/build.py).
  var UNCLEAR_PREFERRED_LABEL = "Compact preferred \u2014 confirm license requirement with employer";
  var UNCLEAR_MENTIONED_LABEL = "Compact mentioned \u2014 wording unclear, confirm with employer";
  var SCHEDULE_WEEKEND_LABELS = {
    required: "Weekend availability required",
    no_weekends: "No weekends required",
    not_stated: "Weekends not stated"
  };
  var RESIDENCE_SCOPE_LABELS = {
    not_stated: "Not stated",
    all_us_except: "All U.S. states except the excluded list",
    nlc_states: "Active NLC member states",
    nlc_states_except: "Active NLC member states except the excluded list",
    listed_states: "Listed states",
    unknown: "Could not reliably determine"
  };
  var RESIDENCE_STATUS_LABELS = {
    parsed: "Parsed",
    not_stated: "Not stated in posting",
    ambiguous: "Needs review \u2014 confirm with employer"
  };
  var TIMEZONE_LABELS = {
    eastern: "Eastern Time",
    central: "Central Time",
    mountain: "Mountain Time",
    pacific: "Pacific Time",
    multiple: "Multiple time zones",
    other: "Other time-zone wording",
    not_stated: "Not stated"
  };
  var TIMEZONE_ORDER = ["eastern", "central", "mountain", "pacific", "multiple", "other", "not_stated"];
  var WEEKEND_LABELS = { required: "Weekends required", no_weekends: "Explicitly no weekends", not_stated: "Not stated" };
  var WEEKEND_ORDER = ["required", "no_weekends", "not_stated"];
  var RESIDENCE_LABELS = {
    required_in_state: "Must live in a listed state",
    restricted_states: "Restricted to listed states",
    restricted_to_posting_locations: "Restricted to posting locations",
    restricted_time_zones: "Restricted by time zone",
    not_stated: "Not stated"
  };
  var RESIDENCE_ORDER = ["required_in_state", "restricted_states", "restricted_to_posting_locations", "restricted_time_zones", "not_stated"];
  var EXPERIENCE_LABELS = { le1: "1 year or less", y2_4: "2\u20134 years", y5plus: "5 or more years", see_requirements: "See employer requirements", not_stated: "Not stated" };
  var EXPERIENCE_ORDER = ["le1", "y2_4", "y5plus", "see_requirements", "not_stated"];
  var ROLE_LABELS = { case_management: "Case management", utilization_review: "Utilization review", telephone_triage: "Telephone triage" };
  var ROLE_ORDER = ["case_management", "utilization_review", "telephone_triage"];

  var LIST_GROUPS = ["license", "tz", "weekend", "role", "exp", "residence", "specialty", "employer"];
  var ENUM_GROUPS = {
    license: LICENSE_ORDER, tz: TIMEZONE_ORDER, weekend: WEEKEND_ORDER,
    role: ROLE_ORDER, exp: EXPERIENCE_ORDER, residence: RESIDENCE_ORDER
  };
  var GROUP_LABELS = {
    license: "License requirements", tz: "Work time zone", weekend: "Weekend schedule",
    role: "Role category", exp: "Experience", residence: "Residence requirements",
    state: "State you live in", specialty: "Specialty", employer: "Employer", q: "Search"
  };

  // -------------------------------------------------------------------------
  // Pure helpers
  // -------------------------------------------------------------------------
  var STATE_NAME_CODES = {
    "Alabama": "AL", "Alaska": "AK", "Arizona": "AZ", "Arkansas": "AR", "California": "CA", "Colorado": "CO",
    "Connecticut": "CT", "Delaware": "DE", "District of Columbia": "DC", "Florida": "FL", "Georgia": "GA",
    "Hawaii": "HI", "Idaho": "ID", "Illinois": "IL", "Indiana": "IN", "Iowa": "IA", "Kansas": "KS", "Kentucky": "KY",
    "Louisiana": "LA", "Maine": "ME", "Maryland": "MD", "Massachusetts": "MA", "Michigan": "MI", "Minnesota": "MN",
    "Mississippi": "MS", "Missouri": "MO", "Montana": "MT", "Nebraska": "NE", "Nevada": "NV", "New Hampshire": "NH",
    "New Jersey": "NJ", "New Mexico": "NM", "New York": "NY", "North Carolina": "NC", "North Dakota": "ND",
    "Ohio": "OH", "Oklahoma": "OK", "Oregon": "OR", "Pennsylvania": "PA", "Rhode Island": "RI",
    "South Carolina": "SC", "South Dakota": "SD", "Tennessee": "TN", "Texas": "TX", "Utah": "UT", "Vermont": "VT",
    "Virginia": "VA", "Washington": "WA", "West Virginia": "WV", "Wisconsin": "WI", "Wyoming": "WY"
  };

  // Deterministic job slug: identical algorithm in edge_render.js and
  // site/static/home-jobs.js. Format: <employer_id slug>--<source_job_id slug>
  // (lowercase ASCII, single hyphens inside a part, double hyphen separating
  // the two parts so single hyphens can never collide).
  function slugPart(value) {
    return String(value === null || value === undefined ? "" : value)
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "");
  }

  function jobSlug(job) {
    if (!job || typeof job !== "object") return "";
    var employer = slugPart(job.employer_id);
    var source = slugPart(job.source_job_id);
    if (!employer || !source) return "";
    return employer + "--" + source;
  }

  function jobDetailPath(jobOrSlug) {
    var slug = typeof jobOrSlug === "string" ? jobOrSlug : jobSlug(jobOrSlug);
    return slug ? "/jobs/remote-rn/job/" + slug + "/" : "";
  }

  function domIdFor(job) {
    // Double hyphen separator: the same collision-free convention as job slugs
    // (employer "a-b" + job "c" can never collide with employer "a" + "b-c").
    return "rn-detail-" + (text(job.employer_id) + "--" + text(job.source_job_id)).replace(/[^A-Za-z0-9_-]+/g, "-");
  }

  function escapeRegExp(s) {
    return String(s).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  // Longest-name-first state-name matcher. Longer names are matched and their
  // character ranges masked before shorter names run, so "West Virginia" only
  // yields WV (never Virginia) and "Washington, D.C." only yields DC (never
  // Washington). "Kansas City" is a city, not Kansas, and is masked up front.
  var LICENSE_STATE_PATTERNS = (function () {
    var patterns = [];
    Object.keys(STATE_NAME_CODES).forEach(function (name) {
      if (name === "District of Columbia" || name === "Washington") return;
      patterns.push({
        code: STATE_NAME_CODES[name],
        word: name,
        source: "\\b" + name.split(/\s+/).map(escapeRegExp).join("\\s+") + "\\b"
      });
    });
    patterns.push({ code: "DC", word: "District of Columbia", source: "\\bDistrict\\s+of\\s+Columbia\\b" });
    patterns.push({ code: "DC", word: "Washington, D.C.", source: "\\bWashington,?\\s*D\\.?\\s*C\\.?\\b" });
    patterns.push({ code: "WA", word: "Washington", source: "\\bWashington\\b" });
    patterns.sort(function (a, b) { return b.word.length - a.word.length; });
    return patterns;
  })();

  function maskRange(len) {
    return new Array(len + 1).join(" ");
  }

  // Full state names named in the employer's license wording only. Deliberately
  // avoids two-letter codes inside free text (IN, OR, ME, OK, HI are words).
  function licenseStatesFor(job) {
    var raw = text(job && job.specified_licenses);
    if (!raw) return [];
    var work = raw.replace(/\bKansas\s+City\b/gi, function (m) { return maskRange(m.length); });
    var taken = [];
    var found = [];
    function overlaps(start, end) {
      for (var i = 0; i < taken.length; i++) {
        if (start < taken[i][1] && end > taken[i][0]) return true;
      }
      return false;
    }
    LICENSE_STATE_PATTERNS.forEach(function (p) {
      var re = new RegExp(p.source, "gi");
      var m;
      while ((m = re.exec(work)) !== null) {
        if (!m[0]) { re.lastIndex++; continue; }
        var start = m.index;
        var end = m.index + m[0].length;
        if (overlaps(start, end)) continue;
        taken.push([start, end]);
        if (found.indexOf(p.code) === -1) found.push(p.code);
      }
    });
    return found.sort();
  }

  function cleanExpandedIds(ids, validJobs) {
    var allowed = {};
    (validJobs || []).forEach(function (j) { allowed[domIdFor(j)] = true; });
    var out = [];
    (Array.isArray(ids) ? ids : []).forEach(function (id) {
      if (typeof id === "string" && allowed[id] && out.indexOf(id) === -1) out.push(id);
    });
    return out;
  }

  function cleanCompareList(ids) {
    var out = [];
    (Array.isArray(ids) ? ids : []).forEach(function (id) {
      if (typeof id === "string" && /^[A-Za-z0-9_-]{1,160}$/.test(id) && out.indexOf(id) === -1 && out.length < 3) out.push(id);
    });
    return out;
  }

  function cleanCompareIds(ids, validJobs) {
    var allowed = {};
    (validJobs || []).forEach(function (j) { allowed[domIdFor(j)] = true; });
    var out = [];
    (Array.isArray(ids) ? ids : []).forEach(function (id) {
      if (typeof id === "string" && /^[A-Za-z0-9_-]{1,160}$/.test(id) && allowed[id] && out.indexOf(id) === -1 && out.length < 3) out.push(id);
    });
    return out;
  }

  // Single pure transition used by the UI for the <=3 comparison list.
  function toggleCompareId(compareIds, id, validJobs) {
    var clean = cleanCompareIds(compareIds, validJobs);
    if (clean.indexOf(id) !== -1) {
      return { compare: clean.filter(function (x) { return x !== id; }), notice: "", full: false };
    }
    if (clean.length >= 3) {
      return { compare: clean, notice: "Compare up to 3 roles. Remove one to add another.", full: true };
    }
    var next = cleanCompareIds(clean.concat([id]), validJobs);
    if (next.indexOf(id) === -1) {
      return { compare: clean, notice: "That role is no longer available to compare.", full: false };
    }
    return { compare: next, notice: "", full: false };
  }

  var VIEW_KEY = "compact-rn-jobs-view";

  // Wave 2 (#08): scope the stored view to the current list pathname so a
  // search made on /jobs/remote-rn/ is never restored on /jobs/remote-rn/triage/.
  function normalizeViewPath(pathname) {
    var p = typeof pathname === "string" ? pathname.trim() : "";
    if (!p) return "";
    p = p.split("?")[0].split("#")[0];
    if (p.charAt(0) !== "/") p = "/" + p;
    p = p.replace(/\/{2,}/g, "/");
    if (p.length > 1) p = p.replace(/\/+$/, "") + "/";
    return p;
  }

  function viewKeyFor(pathname) {
    var p = normalizeViewPath(pathname);
    return p ? VIEW_KEY + ":" + p : VIEW_KEY;
  }

  function cleanStoredQ(q) {
    if (typeof q !== "string") return "";
    return q.replace(/\s+/g, " ").trim().slice(0, 80);
  }

  function buildStoredView(search, scrollY, at, expandedIds, q, compareIds, pathname) {
    var clean = [];
    (Array.isArray(expandedIds) ? expandedIds : []).forEach(function (id) {
      if (typeof id === "string" && /^[A-Za-z0-9_-]{1,160}$/.test(id) && clean.indexOf(id) === -1) clean.push(id);
    });
    var view = {
      search: typeof search === "string" ? search : "",
      scrollY: typeof scrollY === "number" && isFinite(scrollY) && scrollY >= 0 ? scrollY : 0,
      at: typeof at === "number" && isFinite(at) ? at : 0,
      expanded: clean.slice(0, 40),
      q: cleanStoredQ(q),
      compare: cleanCompareList(compareIds)
    };
    var p = normalizeViewPath(pathname);
    if (p) view.path = p;
    return JSON.stringify(view);
  }

  function sanitizeStoredView(raw, search, now, pathname) {
    if (typeof raw !== "string" || !raw) return null;
    var v;
    try { v = JSON.parse(raw); } catch (e) { return null; }
    if (!v || typeof v !== "object") return null;
    if (v.search !== (typeof search === "string" ? search : "")) return null;
    var expectedPath = normalizeViewPath(pathname);
    if (expectedPath) {
      var storedPath = normalizeViewPath(typeof v.path === "string" ? v.path : "");
      if (storedPath !== expectedPath) return null;
    }
    if (typeof v.at !== "number" || !isFinite(v.at)) return null;
    var age = (typeof now === "number" ? now : Date.now()) - v.at;
    if (age < 0 || age >= 6 * 3600 * 1000) return null;
    var expandedIds = [];
    (Array.isArray(v.expanded) ? v.expanded : []).forEach(function (id) {
      if (typeof id === "string" && /^[A-Za-z0-9_-]{1,160}$/.test(id) && expandedIds.indexOf(id) === -1) expandedIds.push(id);
    });
    return {
      scrollY: typeof v.scrollY === "number" && isFinite(v.scrollY) && v.scrollY >= 0 ? v.scrollY : 0,
      at: v.at,
      expanded: expandedIds.slice(0, 40),
      q: cleanStoredQ(v.q),
      compare: cleanCompareList(v.compare)
    };
  }

  // Storage access always degrades gracefully: a blocked sessionStorage must
  // never break filtering or search. pathname is optional for backward
  // compatibility with legacy callers (which keep using the shared key).
  function storeView(storage, value, pathname) {
    try {
      if (!storage || typeof storage.setItem !== "function") return false;
      storage.setItem(viewKeyFor(pathname), String(value));
      return true;
    } catch (e) { return false; }
  }

  function loadStoredView(storage, search, now, pathname) {
    try {
      if (!storage || typeof storage.getItem !== "function") return null;
      var raw = storage.getItem(viewKeyFor(pathname));
      if (!raw) return null;
      return sanitizeStoredView(raw, search, now, pathname);
    } catch (e) { return null; }
  }

  function text(v) { return v === null || v === undefined ? "" : String(v).trim(); }

  function isUnknown(v) {
    var t = text(v).toLowerCase();
    return !t || t === "not stated" || t === "not_stated" || t === "unknown" || t === "n/a";
  }

  function jobValue(v, fallback) {
    return isUnknown(v) ? (fallback === undefined ? "Not stated" : fallback) : text(v);
  }

  function formatDay(iso) {
    var t = Date.parse(iso || "");
    if (isNaN(t)) return "Not stated";
    var d = new Date(t);
    return MONTHS[d.getUTCMonth()] + " " + d.getUTCDate() + ", " + d.getUTCFullYear();
  }

  // B01: date-only values stay day-level (no invented 00:00 UTC); values with a
  // time component are shown to the minute in UTC.
  function formatDatePrecision(iso) {
    var s = text(iso);
    if (!s || isUnknown(s)) return "none";
    if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return "day";
    if (/^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/.test(s)) return isNaN(Date.parse(s)) ? "none" : "minute";
    if (isNaN(Date.parse(s))) return "none";
    return "day";
  }

  function formatDayShort(iso) {
    var t = Date.parse(iso || "");
    if (isNaN(t)) return "Not stated";
    var d = new Date(t);
    return MONTHS_SHORT[d.getUTCMonth()] + " " + d.getUTCDate() + ", " + d.getUTCFullYear();
  }

  function formatTimestampUtc(iso) {
    var precision = formatDatePrecision(iso);
    if (precision === "none") return "Not stated";
    var t = Date.parse(text(iso));
    if (isNaN(t)) return "Not stated";
    var d = new Date(t);
    var day = MONTHS_SHORT[d.getUTCMonth()] + " " + d.getUTCDate() + ", " + d.getUTCFullYear();
    if (precision !== "minute") return day;
    var hh = d.getUTCHours() < 10 ? "0" + d.getUTCHours() : String(d.getUTCHours());
    var mm = d.getUTCMinutes() < 10 ? "0" + d.getUTCMinutes() : String(d.getUTCMinutes());
    return day + " \u00b7 " + hh + ":" + mm + " UTC";
  }

  // Quick-filter buttons derived only from values that exist in the current supply.
  function quickFilterSpec(options) {
    var out = [];
    function has(group, value) {
      var list = options && options[group] ? options[group] : [];
      return list.some(function (o) { return o.value === value && o.count > 0; });
    }
    if (has("license", "accepted")) out.push({ group: "license", value: "accepted", label: "Compact accepted" });
    if (has("license", "required")) out.push({ group: "license", value: "required", label: "Compact required" });
    if (has("weekend", "no_weekends")) out.push({ group: "weekend", value: "no_weekends", label: "No weekends" });
    if (has("role", "case_management")) out.push({ group: "role", value: "case_management", label: "Case management" });
    if (has("role", "utilization_review")) out.push({ group: "role", value: "utilization_review", label: "Utilization review" });
    if (has("role", "telephone_triage")) out.push({ group: "role", value: "telephone_triage", label: "Telephone triage" });
    return out;
  }

  function quickStateOptions(jobs, cfg, states) {
    var out = [];
    (states || []).forEach(function (s) {
      for (var i = 0; i < (jobs || []).length; i++) {
        if (stateMatches(jobs[i], s.code, cfg || {})) { out.push({ value: s.code, label: s.name }); break; }
      }
    });
    return out;
  }

  // Row model for the side-by-side comparison panel.
  function compareSummary(job, cfg) {
    var rows = [];
    rows.push({
      key: "employer",
      label: "Employer & Job ID",
      value: jobValue(job.employer_name, "Not stated") + " \u00b7 Job ID " + jobValue(job.source_job_id, "Not stated")
    });
    rows.push({
      key: "role",
      label: "Role category",
      value: ROLE_LABELS[text(job.role_family)] || jobValue(job.role_family, "Not stated")
    });
    rows.push({
      key: "license",
      label: "License requirement",
      value: jobRuleLabel(job),
      extra: compactPreferred(job) ? PREFERRED_NOTE : ""
    });
    var resInfo = residenceStructured(job);
    var allowed = allowedStatesFor(job, cfg || {});
    var resExtra = [];
    if (allowed.status === "parsed" && allowed.states.length) resExtra.push("Allowed: " + allowed.states.join(", "));
    if (resInfo.excluded && resInfo.excluded.length) resExtra.push("Excluded: " + resInfo.excluded.join(", "));
    rows.push({
      key: "residency",
      label: "Residency",
      value: residenceShort(job),
      extra: resExtra.join(" \u00b7 ")
    });
    var tzInfoCmp = timezoneInfo(job);
    var shiftCmp = jobValue(job.shift_text, "");
    var tzCmp = jobValue(job.work_timezone,
      (tzInfoCmp.bucket !== "not_stated" && tzInfoCmp.bucket !== "other")
        ? timezoneShiftLabel(tzInfoCmp)
        : (shiftCmp ? "Time zone not stated" : "Not stated"));
    rows.push({
      key: "schedule",
      label: "Work time zone & schedule",
      value: tzCmp + " \u00b7 " + (shiftCmp || "Not stated")
    });
    rows.push({ key: "weekend", label: "Weekends", value: weekendText(job) });
    var expParts = [experienceLabel(job)];
    if (!isUnknown(job.required_experience)) expParts.push(text(job.required_experience));
    rows.push({ key: "experience", label: "Experience", value: expParts.join(" \u00b7 ") });
    rows.push({
      key: "pay",
      label: "Pay",
      value: isUnknown(job.salary_text) ? "Not publicly stated by the employer." : text(job.salary_text)
    });
    rows.push({
      key: "dates",
      label: "Posted date & last verified (UTC)",
      value: (isUnknown(job.posted_at) ? "Posted date not stated" : "Posted " + formatDayShort(job.posted_at)) +
        " \u00b7 Last verified " + formatTimestampUtc(job.last_verified_at)
    });
    return rows;
  }

  /* Base license conclusion: required / accepted / not_accepted / unclear.
   * Conflict is a separate verification flag. "Compact preferred" is an
   * independent boolean (job.compact_preferred) and never replaces the base
   * conclusion. */
  function licenseBucket(job) {
    if (job && job.compact_conflict) return "conflict";
    var rule = text(job && job.compact_rule);
    if (rule === "required" || rule === "accepted" || rule === "not_accepted" || rule === "unclear") return rule;
    return "unclear";
  }

  function compactPreferred(job) {
    return !!(job && job.compact_preferred);
  }

  function mentionsCompact(job) {
    if (!job || typeof job !== "object") return false;
    var parts = [job.license_evidence_short, job.compact_evidence_short, job.specified_licenses];
    for (var i = 0; i < parts.length; i++) {
      if (typeof parts[i] === "string" && /\b(?:compact|multi-?state)\b/i.test(parts[i])) return true;
    }
    return false;
  }

  function jobRuleLabel(job) {
    var base = licenseBucket(job);
    if (base !== "unclear") return JOB_RULE_LABELS[base] || JOB_RULE_LABELS.unclear;
    if (compactPreferred(job)) return UNCLEAR_PREFERRED_LABEL;
    if (mentionsCompact(job)) return UNCLEAR_MENTIONED_LABEL;
    return JOB_RULE_LABELS.unclear;
  }

  function preferredLabel(job) {
    return compactPreferred(job) ? PREFERRED_NOTE : "";
  }

  /* License filter values read the base conclusion and the preferred flag
   * independently: selecting "accepted" includes accepted + preferred roles,
   * selecting "preferred" matches every preferred role, and selecting both
   * returns each matching job once (filterJobs runs on the job array). */
  function licenseMatches(job, selected) {
    if (!selected || !selected.length) return true;
    var base = licenseBucket(job);
    var pref = compactPreferred(job);
    for (var i = 0; i < selected.length; i++) {
      var v = selected[i];
      if (v === "preferred") {
        if (pref) return true;
        continue;
      }
      if (v === "conflict") {
        if (base === "conflict") return true;
        continue;
      }
      if (base !== "conflict" && base === v) return true;
    }
    return false;
  }

  /* Time-zone parser (V2-A01 P1-02). Residence time-zone limits and shift
   * time zones are kept separate. Two-letter abbreviations (ET/CT/MT/PT) are
   * only read in an explicit time-zone context so "Connecticut (CT)" is never
   * treated as Central Time. The employer's original wording is preserved. */
  var ZONE_LOOKUP = {
    ET: "eastern", EST: "eastern", EDT: "eastern", EASTERN: "eastern",
    CT: "central", CST: "central", CDT: "central", CENTRAL: "central",
    MT: "mountain", MST: "mountain", MDT: "mountain", MOUNTAIN: "mountain",
    PT: "pacific", PST: "pacific", PDT: "pacific", PACIFIC: "pacific"
  };
  var TIMEZONE_KEYS = ["eastern", "central", "mountain", "pacific"];
  var ZONE_TOKEN_ALT = "(?:ET|CT|MT|PT|EST|EDT|CST|CDT|MST|MDT|PST|PDT)";
  var ZONE_TOKEN_LIST_ALT = ZONE_TOKEN_ALT + "(?:\\s*[/,&]\\s*" + ZONE_TOKEN_ALT + ")*";

  function zoneKey(token) {
    var t = String(token || "").toUpperCase().replace(/\./g, "").trim();
    return ZONE_LOOKUP[t] || "";
  }

  function zoneDisplay(raw) {
    var t = String(raw || "").replace(/\s+/g, " ").trim();
    if (/^[A-Za-z]{2,3}$/.test(t) && ZONE_LOOKUP[t.toUpperCase()]) return t.toUpperCase();
    return t;
  }

  function joinZoneTokens(tokens) {
    return (tokens || []).map(function (t) { return zoneDisplay(t.raw); }).join("/");
  }

  function mergeZoneTokens(base, extra) {
    var out = (base || []).slice();
    (extra || []).forEach(function (t) {
      var dup = out.some(function (x) { return x.key === t.key && zoneDisplay(x.raw).toLowerCase() === zoneDisplay(t.raw).toLowerCase(); });
      if (!dup) out.push(t);
    });
    return out;
  }

  function splitZoneList(str, baseIndex) {
    var out = [];
    var re = /\b(EST|EDT|CST|CDT|MST|MDT|PST|PDT|ET|CT|MT|PT)\b/gi;
    var m;
    while ((m = re.exec(str)) !== null) {
      var key = zoneKey(m[1]);
      if (key) out.push({ index: baseIndex + m.index, raw: m[1], key: key });
    }
    return out;
  }

  function timezoneTokens(seg, allowBareCodes) {
    var s = String(seg || "");
    var found = [];
    var m;
    var re3 = /\b(eastern|est|edt|central|cst|cdt|mountain|mst|mdt|pacific|pst|pdt)\b/gi;
    while ((m = re3.exec(s)) !== null) {
      var k3 = zoneKey(m[1]);
      if (k3) found.push({ index: m.index, raw: m[1], key: k3 });
    }
    var reList = new RegExp("\\b(" + ZONE_TOKEN_LIST_ALT + ")\\s+time\\s*zones?\\b", "gi");
    while ((m = reList.exec(s)) !== null) {
      found = found.concat(splitZoneList(m[1], m.index));
    }
    var reAfterClock = /\b(?:\d{1,2}(?::\d{2})?\s*(?:[aApP]\.?[mM]\.?)|\d{1,2}:\d{2})(?:\s*(?:[-\u2013\u2014]|to)\s*\d{1,2}(?::\d{2})?\s*(?:[aApP]\.?[mM]\.?)?)?\s+((?:ET|CT|MT|PT|EST|EDT|CST|CDT|MST|MDT|PST|PDT)(?:\s*[/&]\s*(?:ET|CT|MT|PT|EST|EDT|CST|CDT|MST|MDT|PST|PDT))*)/g;
    while ((m = reAfterClock.exec(s)) !== null) {
      found = found.concat(splitZoneList(m[1], m.index + m[0].length - m[1].length));
    }
    var reAfterRange = /\b\d{1,2}\s*(?:[-\u2013\u2014]|to)\s*\d{1,2}\s+((?:ET|CT|MT|PT|EST|EDT|CST|CDT|MST|MDT|PST|PDT)(?:\s*[/&]\s*(?:ET|CT|MT|PT|EST|EDT|CST|CDT|MST|MDT|PST|PDT))*)/g;
    while ((m = reAfterRange.exec(s)) !== null) {
      found = found.concat(splitZoneList(m[1], m.index + m[0].length - m[1].length));
    }
    var rePair = /\b((?:ET|PT)\s*[/&]\s*(?:ET|CT|MT|PT)|(?:ET|CT|MT|PT)\s*[/&]\s*(?:ET|PT))\b/g;
    while ((m = rePair.exec(s)) !== null) {
      found = found.concat(splitZoneList(m[1], m.index));
    }
    if (allowBareCodes) {
      var reBare = /\b(ET|CT|MT|PT)\b/g;
      while ((m = reBare.exec(s)) !== null) {
        var kb = zoneKey(m[1]);
        if (kb) found.push({ index: m.index, raw: m[1], key: kb });
      }
    }
    found.sort(function (a, b) { return a.index - b.index; });
    var out = [], seen = {};
    found.forEach(function (t) {
      var k = t.key + "|" + zoneDisplay(t.raw).toLowerCase();
      if (seen[k]) return;
      seen[k] = true;
      out.push(t);
    });
    return out;
  }

  function hasShiftIndicator(seg) {
    var s = String(seg || "");
    return /(\d{1,2}(?::\d{2})?\s*(?:[aApP]\.?[mM]\.?))|(\d{1,2}:\d{2})|\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday|mon|tue|wed|thu|fri|sat|sun)\b|\b(hours?|shift|schedule|full-time|part-time)\b/i.test(s);
  }

  function hasResidenceKeyword(seg) {
    return /\b(located in|reside|resides|residing|residents?|must live|live in|lives in|residency|based in|must be based|commuting|commutable)\b/i.test(seg);
  }

  function timezoneInfo(input) {
    var isJob = !!(input && typeof input === "object");
    var raw = isJob ? text(input.work_timezone) : text(input);
    var structuredRes = [], structuredShift = [], structuredWindow = "", source = "none";
    if (isJob) {
      var rz = input.residence_zones;
      if (rz !== undefined && rz !== null && text(rz) !== "" && !isUnknown(rz)) {
        var rzText = Array.isArray(rz) ? rz.join("/") : text(rz);
        structuredRes = timezoneTokens(rzText, true);
        if (structuredRes.length) source = "structured";
      }
      var stz = input.shift_timezone;
      if (stz !== undefined && stz !== null && text(stz) !== "" && !isUnknown(stz)) {
        var stzText = Array.isArray(stz) ? stz.join("/") : text(stz);
        structuredShift = timezoneTokens(stzText, true);
        if (structuredShift.length) source = "structured";
      }
      var sw = input.shift_window;
      if (sw !== undefined && sw !== null && text(sw) !== "" && !isUnknown(sw)) {
        structuredWindow = text(sw);
        if (source === "none") source = "structured";
      }
    }
    var shiftFallback = (isJob && isUnknown(raw) && !structuredShift.length && !structuredRes.length)
      ? text(input.shift_text)
      : "";
    if (isUnknown(raw) && !structuredShift.length && !structuredRes.length && isUnknown(shiftFallback)) {
      return { bucket: "not_stated", buckets: [], residenceZones: structuredRes, shiftZones: structuredShift, residenceText: joinZoneTokens(structuredRes), shiftText: joinZoneTokens(structuredShift), shiftWindow: structuredWindow, evidence: raw, source: source };
    }
    var rawRes = [], rawShift = [], rawShiftSegs = [];
    if (!isUnknown(raw)) {
      var allowBare = /^\s*(ET|PT)(\s+(hours?|shift|schedule))?\s*$/i.test(raw);
      raw.split(/[;\n]+/).forEach(function (seg) {
        var s = text(seg);
        if (!s) return;
        var toks = timezoneTokens(s, allowBare);
        var residenceSeg = hasResidenceKeyword(s) || (!hasShiftIndicator(s) && /\btime\s*zones\b/i.test(s));
        if (toks.length) {
          if (residenceSeg) rawRes = mergeZoneTokens(rawRes, toks);
          else { rawShift = mergeZoneTokens(rawShift, toks); rawShiftSegs.push(s); }
        } else if (hasShiftIndicator(s)) {
          rawShiftSegs.push(s);
        }
      });
      if (source === "none") source = "parsed";
    } else if (!isUnknown(shiftFallback)) {
      shiftFallback.split(/[;\n]+/).forEach(function (seg) {
        var s = text(seg);
        if (!s) return;
        var toks = timezoneTokens(s, false);
        var residenceSeg = hasResidenceKeyword(s) || (!hasShiftIndicator(s) && /\btime\s*zones\b/i.test(s));
        if (toks.length && !residenceSeg) {
          rawShift = mergeZoneTokens(rawShift, toks);
          rawShiftSegs.push(s);
        }
      });
      if (rawShift.length && source === "none") source = "shift_fallback";
    }
    var resTokens = structuredRes.length ? structuredRes : rawRes;
    var shiftTokens = structuredShift.length ? structuredShift : rawShift;
    var shiftWindow = structuredWindow || rawShiftSegs.join("; ");
    var keys = [];
    shiftTokens.forEach(function (t) {
      if (TIMEZONE_KEYS.indexOf(t.key) !== -1 && keys.indexOf(t.key) === -1) keys.push(t.key);
    });
    keys.sort(function (a, b) { return TIMEZONE_KEYS.indexOf(a) - TIMEZONE_KEYS.indexOf(b); });
    var bucket;
    if (keys.length === 0) bucket = (resTokens.length || isUnknown(raw)) ? "not_stated" : "other";
    else if (keys.length === 1) bucket = keys[0];
    else bucket = "multiple";
    return {
      bucket: bucket, buckets: keys,
      residenceZones: resTokens, shiftZones: shiftTokens,
      residenceText: joinZoneTokens(resTokens), shiftText: joinZoneTokens(shiftTokens),
      shiftWindow: shiftWindow, evidence: raw, source: source
    };
  }

  function timezoneBucket(input) {
    return timezoneInfo(input).bucket;
  }

  function timezoneBuckets(input) {
    return timezoneInfo(input).buckets;
  }

  function timezoneMatches(input, selected) {
    if (!selected || !selected.length) return true;
    var info = timezoneInfo(input);
    if (selected.indexOf(info.bucket) !== -1) return true;
    for (var i = 0; i < info.buckets.length; i++) {
      if (selected.indexOf(info.buckets[i]) !== -1) return true;
    }
    return false;
  }

  function timezoneShiftLabel(info) {
    if (info.bucket === "multiple") return "Multiple time zones" + (info.shiftText ? " (" + info.shiftText + ")" : "");
    if (info.bucket === "other") return "Other time-zone wording";
    if (info.bucket === "not_stated") return "Time zone not stated";
    var base = TIMEZONE_LABELS[info.bucket] || "Time zone stated";
    if (info.shiftText && /^[A-Z]{2,3}(\/[A-Z]{2,3})*$/.test(info.shiftText)) return base + " (" + info.shiftText + ")";
    return base;
  }

  function weekendBucket(job) {
    var rule = text(job && job.weekend_rule);
    if (rule === "required") return "required";
    if (rule === "explicitly_free") return "no_weekends";
    return "not_stated";
  }

  function weekendText(job) {
    var b = weekendBucket(job);
    if (b === "required") return "Weekend availability required";
    if (b === "no_weekends") return "No weekends required (stated in the posting)";
    return "Not stated";
  }

  function residenceKey(job) {
    var rule = text(job && job.residence_rule) || "not_stated";
    return RESIDENCE_LABELS[rule] ? rule : "not_stated";
  }

  /* Structured residence facts computed by the data layer. The browser never
   * re-parses employer prose; missing structured fields fail closed (no state
   * filter matches) rather than guessing. */
  function residenceStructured(job) {
    var scope = text(job && job.residence_scope);
    var status = text(job && job.residence_parse_status);
    var allowedSrc = job && Array.isArray(job.residence_allowed_codes) ? job.residence_allowed_codes : (job && Array.isArray(job.allowed_residence_state_codes) ? job.allowed_residence_state_codes : null);
    var excludedSrc = job && Array.isArray(job.residence_excluded_codes) ? job.residence_excluded_codes : (job && Array.isArray(job.excluded_residence_state_codes) ? job.excluded_residence_state_codes : null);
    var allowed = Array.isArray(allowedSrc) ? allowedSrc.slice() : [];
    var excluded = Array.isArray(excludedSrc) ? excludedSrc.slice() : [];
    var restrictions = text(job && job.residence_restrictions_text);
    var evidence = text(job && job.residence_evidence) || text(job && job.allowed_residence_states);
    if (!status && !scope) {
      return { scope: "unknown", status: "ambiguous", allowed: [], excluded: [], restrictions: "", evidence: evidence };
    }
    return { scope: scope || "unknown", status: status || "ambiguous", allowed: allowed, excluded: excluded, restrictions: restrictions, evidence: evidence };
  }

  function residenceSummary(job) {
    var r = residenceStructured(job);
    var rule = residenceKey(job);
    if (rule === "restricted_time_zones") {
      // Time-zone limits never name states, so they are never "Not stated" and
      // never match a state filter. A parsed state list is not expected for
      // this rule, but if one ever arrives the structured wording below wins.
      var hasParsedStates = r.status === "parsed" && r.scope !== "unknown" && r.scope !== "not_stated";
      if (!hasParsedStates) return "Restricted by time zone \u2014 confirm with employer";
    }
    if (r.status === "not_stated" || r.scope === "not_stated") return "Not stated";
    if (r.status !== "parsed" || r.scope === "unknown") {
      return rule === "not_stated" ? "Not stated" : "Wording unclear \u2014 confirm with employer";
    }
    var codes = r.allowed.join(", ");
    var exc = r.excluded.join(", ");
    var note = r.restrictions ? " (" + r.restrictions + ")" : "";
    if (r.scope === "all_us_except") return "All states except " + (exc || "none listed") + note;
    if (r.scope === "nlc_states") return "Must live in an active NLC state" + note;
    if (r.scope === "nlc_states_except") return "Restricted to: NLC member states except " + (exc || "none listed") + note;
    var prefix = {
      required_in_state: "Must live in: ",
      restricted_states: "Restricted to: ",
      restricted_to_posting_locations: "Near posted locations: "
    }[rule] || "Listed states: ";
    if (r.restrictions) return prefix + codes + " \u2014 " + r.restrictions + " (not all of " + codes + ")";
    return prefix + codes;
  }

  function residenceText(job) { return residenceSummary(job); }
  function residenceShort(job) { return residenceSummary(job); }

  /* Experience parser (V2-A01 P1-01). Conservative: structured fields win,
   * then required_experience prose (never preferred_experience). English
   * numbers, parenthesized digits, month conversion, ranges and 5+ are parsed;
   * complex OR alternative paths and nested specialty year requirements go to
   * see_requirements instead of guessing. */
  var NUMBER_WORDS = {
    zero: 0, one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8,
    nine: 9, ten: 10, eleven: 11, twelve: 12, thirteen: 13, fourteen: 14, fifteen: 15,
    sixteen: 16, seventeen: 17, eighteen: 18, nineteen: 19, twenty: 20, thirty: 30,
    forty: 40, fifty: 50, sixty: 60
  };

  function numberToken(tok) {
    var t = String(tok || "").toLowerCase().trim();
    if (!t) return NaN;
    if (/^\d+(?:\.\d+)?$/.test(t)) return parseFloat(t);
    if (NUMBER_WORDS.hasOwnProperty(t)) return NUMBER_WORDS[t];
    return NaN;
  }

  function normalizeExperienceText(value) {
    var s = text(value);
    if (!s) return "";
    s = s.replace(/[\u2013\u2014]/g, "-");
    s = s.replace(/\b(one|two|three|four|five|six|seven|eight|nine|ten)\s*\(\s*\d+\s*\)/gi, "$1");
    return s.replace(/\s+/g, " ").trim();
  }

  function isPreferredOnlyClause(p) {
    var pref = /\b(preferred|preferably|desirable|a plus|nice to have|bonus)\b/i.test(p);
    var req = /\b(required|require|requires|minimum|min\.?|at least|must)\b/i.test(p);
    return pref && !req;
  }

  function stripPreferredExperience(s) {
    var t = s.replace(/\bor\s+(?:\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten)\s*(?:years?|yrs?|months?|mos?)[^,.;]*\b(preferred|preferably|desirable|a plus)\b/gi, "");
    var clauses = [];
    t.split(/;\s*/).forEach(function (clause) {
      var c = clause.trim();
      if (!c) return;
      var rawParts = c.split(/,\s*/);
      if (rawParts.length === 1) {
        if (!isPreferredOnlyClause(c)) clauses.push(c);
        return;
      }
      var kept = [];
      for (var i = 0; i < rawParts.length; i++) {
        var part = rawParts[i].trim();
        if (!part) continue;
        // Once a comma sub-clause switches into preferred/preferably wording
        // (e.g. "3+ years clinical experience, preferably in acute care, ..."),
        // drop that preferred tail while keeping the preceding required clause.
        if (isPreferredOnlyClause(part)) {
          if (i > 0) break;
          continue;
        }
        kept.push(part);
      }
      if (kept.length) clauses.push(kept.join(", "));
    });
    return clauses.join("; ");
  }

  function expFmtNum(n) {
    return String(Math.round(n * 100) / 100);
  }

  function hasComplexExperienceOr(s) {
    var raw = String(s || "");
    // A requirement ending with a colon points at a list that is not part of
    // the captured text; one short label cannot represent it losslessly.
    if (/:\s*$/.test(raw.trim())) return true;
    var t = raw.replace(/\([^)]*\)/g, " ");
    t = t.replace(/,\s*or\s+(?:an?\s+)?equivalent combination of education and experience/gi, "");
    var durWord = "(?:\\d+(?:\\.\\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty)";
    var dur = "\\b" + durWord + "\\s*(?:years?|yrs?|months?|mos?)\\b";
    if (new RegExp(dur + "[^.;]*\\bor\\b[^.;]*?" + dur, "i").test(t)) return true;
    // "2 years ... plus 2 years ..." = two separate duration requirements.
    if (new RegExp(dur + "[^.;]*\\bplus\\b[^.;]*?" + dur, "i").test(t)) return true;
    if (/\b\d+\s+or\s+\d+\s*(?:years?|yrs?|months?|mos?)\b/i.test(t)) return true;
    var m;
    var reClause = /,\s*or\s+([^,.;]+)/gi;
    while ((m = reClause.exec(t)) !== null) {
      var rhs = m[1].trim();
      if (/\b(degree|bachelor|master|bsn|msn|associate|diploma|graduate|education|equivalent)\b/i.test(rhs)) continue;
      if (/\b(experience|years?|yrs?|months?)\b/i.test(rhs)) return true;
    }
    return false;
  }

  function hasNestedSpecialtyYears(s) {
    var t = s.replace(/\([^)]*\)/g, " ");
    var durWord = "(?:\\d+(?:\\.\\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty)";
    var reDur = new RegExp("\\b" + durWord + "\\s*(?:years?|yrs?|months?|mos?)\\b", "gi");
    var count = (t.match(reDur) || []).length;
    if (count < 2) return false;
    return /\b(including|of which|thereof|within which)\b/i.test(t);
  }

  /* Detailed parse shared by the filter bucket and the card label: returns
   * the highest parsed duration in years plus a faithful short display label
   * ("2+ years" / "1 year" / "6 months" / "2–4 years"). Complex/multi-condition
   * text yields { complex: true } and the card shows See employer requirements. */
  function analyzeExperienceDetail(value) {
    var normalized = normalizeExperienceText(value);
    if (!normalized) return { years: null, complex: false, display: "" };
    var cleaned = stripPreferredExperience(normalized);
    if (!cleaned) return { years: null, complex: false, display: "" };
    if (hasComplexExperienceOr(cleaned) || hasNestedSpecialtyYears(cleaned)) return { years: null, complex: true, display: "" };
    var num = "(\\d+(?:\\.\\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty)";
    var re = new RegExp("\\b" + num + "\\s*(?:(?:-|\\bto\\b)\\s*" + num + ")?\\s*(\\+)?\\s*(years?|yrs?|months?|mos?)\\b", "gi");
    var best = null;
    var m;
    while ((m = re.exec(cleaned)) !== null) {
      var low = numberToken(m[1]);
      if (!isFinite(low)) continue;
      var unit = String(m[4] || "").toLowerCase();
      var month = /^month|^mo/.test(unit);
      var years = month ? low / 12 : low;
      if (best === null || years > best.years) {
        var high = m[2] ? numberToken(m[2]) : null;
        best = { low: low, high: isFinite(high) ? high : null, plus: !!m[3], month: month, years: years };
      }
    }
    if (!best) return { years: null, complex: false, display: "" };
    var plural = best.month ? "months" : "years";
    var unitLabel = best.month ? "month" : "year";
    var display;
    if (best.high !== null) display = expFmtNum(best.low) + "\u2013" + expFmtNum(best.high) + " " + plural;
    else if (best.plus) display = expFmtNum(best.low) + "+ " + plural;
    else display = expFmtNum(best.low) + " " + (best.low === 1 ? unitLabel : plural);
    return { years: best.years, complex: false, display: display };
  }

  function analyzeExperienceText(value) {
    var d = analyzeExperienceDetail(value);
    return { years: d.complex ? null : d.years, complex: d.complex };
  }

  function minYears(value) {
    return analyzeExperienceText(value).years;
  }

  function structuredExperienceStatus(job) {
    return text(job && job.experience_parse_status).toLowerCase();
  }

  function structuredExperienceYears(job) {
    if (!job) return null;
    var sm = job.experience_min_years;
    if (sm === null || sm === undefined || text(sm) === "") return null;
    var n = Number(sm);
    return (isFinite(n) && n >= 0) ? n : null;
  }

  function minYearsForJob(job) {
    if (!job) return null;
    var st = structuredExperienceStatus(job);
    if (st === "see_requirements" || st === "complex" || st === "ambiguous" || st === "conflict" || st === "needs_review" || st === "unclear") return null;
    var sy = structuredExperienceYears(job);
    if (sy !== null) return sy;
    if (st === "not_stated" || st === "none") return null;
    return analyzeExperienceText(job.required_experience).years;
  }

  function bucketFromYears(y) {
    if (y === null || y === undefined || !isFinite(y)) return "not_stated";
    if (y <= 1) return "le1";
    if (y <= 4) return "y2_4";
    return "y5plus";
  }

  function experienceBucket(job) {
    if (!job) return "not_stated";
    var st = structuredExperienceStatus(job);
    if (st === "see_requirements" || st === "complex" || st === "ambiguous" || st === "conflict" || st === "needs_review" || st === "unclear") return "see_requirements";
    var sy = structuredExperienceYears(job);
    if (sy !== null) return bucketFromYears(sy);
    if (st === "not_stated" || st === "none") return "not_stated";
    var raw = text(job.required_experience);
    if (isUnknown(raw)) return "not_stated";
    var a = analyzeExperienceText(raw);
    if (a.complex) return "see_requirements";
    return bucketFromYears(a.years);
  }

  function experienceLabel(job) {
    return EXPERIENCE_LABELS[experienceBucket(job)] || EXPERIENCE_LABELS.not_stated;
  }

  // List cards show an exact duration read from the posting when one can be
  // parsed losslessly and agrees with the filter bucket; complex/multi-condition
  // and not_stated postings show the conservative bucket label. The bucket
  // range label ("2–4 years") is never presented as the employer's wording.
  function experienceCardLabel(job) {
    if (!job || typeof job !== "object") return "Not stated";
    var bucket = experienceBucket(job);
    if (bucket === "see_requirements") return "See employer requirements";
    if (bucket === "not_stated") return "Not stated";
    var sy = structuredExperienceYears(job);
    var raw = text(job && job.required_experience);
    if (raw && !isUnknown(raw)) {
      var detail = analyzeExperienceDetail(raw);
      if (!detail.complex && detail.display && bucketFromYears(detail.years) === bucket && (sy === null || detail.years === sy)) {
        return detail.display;
      }
    }
    if (sy !== null) return expFmtNum(sy) + "+ years";
    return "See employer requirements";
  }

  function scheduleShort(job) {
    var tzText = timezoneShiftLabel(timezoneInfo(job || {}));
    var we = SCHEDULE_WEEKEND_LABELS[weekendBucket(job)] || SCHEDULE_WEEKEND_LABELS.not_stated;
    return tzText + " \u00b7 " + we;
  }

  /* Pure field model for the list card key facts (License / Residency /
   * Schedule / Experience). buildCard() renders exactly these strings and the
   * SSR/client parity regression compares edge_render.js jobCardHtml() against
   * this object field by field. */
  function cardFields(job) {
    var resKey = residenceKey(job);
    var tzInfo = timezoneInfo(job || {});
    var specified = jobValue(job.specified_licenses, "");
    return {
      license: jobRuleLabel(job),
      preferredNote: compactPreferred(job) ? preferredLabel(job) : "",
      specified: specified,
      residency: residenceShort(job),
      residencyStrong: resKey === "required_in_state" || resKey === "restricted_states" || residenceStructured(job).scope === "nlc_states",
      residencyZones: (resKey === "restricted_time_zones" && tzInfo.residenceText) ? "Time zones named: " + tzInfo.residenceText : "",
      schedule: scheduleShort(job),
      experience: experienceCardLabel(job)
    };
  }

  function allowedStatesFor(job, cfg) {
    var r = residenceStructured(job);
    if (r.status !== "parsed") {
      return {
        mode: r.status === "not_stated" || r.scope === "not_stated" ? "none" : "unknown",
        scope: r.scope, status: r.status, states: [],
        excluded: r.excluded.slice(), restrictions: r.restrictions, evidence: r.evidence
      };
    }
    var excluded = r.excluded.slice();
    var states = r.allowed.filter(function (c) { return excluded.indexOf(c) === -1; });
    var mode = "explicit";
    if (r.scope === "all_us_except") mode = "all_except";
    else if (r.scope === "nlc_states" || r.scope === "nlc_states_except") mode = "nlc";
    return {
      mode: mode, scope: r.scope, status: r.status, states: states,
      excluded: excluded, restrictions: r.restrictions, evidence: r.evidence
    };
  }

  function stateMatches(job, code, cfg) {
    if (!code) return true;
    var allowed = allowedStatesFor(job, cfg);
    if (allowed.status !== "parsed") return false;
    if (allowed.excluded.indexOf(code) !== -1) return false;
    return allowed.states.indexOf(code) !== -1;
  }

  function defaultState() {
    return { q: "", license: [], tz: [], weekend: [], role: [], exp: [], residence: [], state: "", specialty: [], employer: [], sort: "posted" };
  }

  function queryKey(pair) {
    var i = pair.indexOf("=");
    var k = i === -1 ? pair : pair.slice(0, i);
    try { k = decodeURIComponent(k.replace(/\+/g, " ")); } catch (e) { /* keep raw key */ }
    return k;
  }

  // Free-text search (?q=) is never part of the shareable URL: these helpers
  // detect a legacy ?q= parameter and strip it while keeping every other
  // (controlled, enumerated) parameters unchanged.
  function hasQParam(search) {
    if (!search) return false;
    var s = String(search);
    if (s.charAt(0) === "?") s = s.slice(1);
    if (!s) return false;
    return s.split("&").some(function (pair) {
      if (!pair) return false;
      return queryKey(pair) === "q";
    });
  }

  function stripQParam(search) {
    if (!search) return "";
    var s = String(search);
    if (s.charAt(0) === "?") s = s.slice(1);
    if (!s) return "";
    var kept = s.split("&").filter(function (pair) {
      if (!pair) return false;
      return queryKey(pair) !== "q";
    });
    return kept.length ? "?" + kept.join("&") : "";
  }

  function parseQuery(search) {
    var out = defaultState();
    if (!search) return out;
    var s = String(search);
    if (s.charAt(0) === "?") s = s.slice(1);
    s.split("&").forEach(function (pair) {
      if (!pair) return;
      var i = pair.indexOf("=");
      var k = i === -1 ? pair : pair.slice(0, i);
      var v = i === -1 ? "" : pair.slice(i + 1);
      try {
        k = decodeURIComponent(k.replace(/\+/g, " "));
        v = decodeURIComponent(v.replace(/\+/g, " "));
      } catch (e) { return; }
      if (k === "q") {
        out.q = v.replace(/\s+/g, " ").trim().slice(0, 80);
      } else if (ENUM_GROUPS[k]) {
        var allowed = ENUM_GROUPS[k];
        v.split(",").forEach(function (x) {
          x = x.trim();
          if (x && allowed.indexOf(x) !== -1 && out[k].indexOf(x) === -1) out[k].push(x);
        });
      } else if (k === "state") {
        var u = v.trim().toUpperCase();
        if (/^[A-Z]{2}$/.test(u) && ALL_STATE_CODES.indexOf(u) !== -1) out.state = u;
      } else if (k === "specialty" || k === "employer") {
        v.split(",").forEach(function (x) {
          x = x.trim();
          if (x && out[k].indexOf(x) === -1 && out[k].length < 30) out[k].push(x);
        });
      } else if (k === "sort") {
        if (v === "posted" || v === "verified") out.sort = v;
      }
    });
    return out;
  }

  function toQuery(state) {
    var parts = [];
    function add(k, v) { if (v) parts.push(k + "=" + encodeURIComponent(v)); }
    function addList(k, arr) { if (arr && arr.length) parts.push(k + "=" + arr.map(encodeURIComponent).join(",")); }
    // Free-text search (state.q) is intentionally never serialized into the URL.
    ["license", "tz", "weekend", "role", "exp", "residence"].forEach(function (k) { addList(k, state[k]); });
    if (state.state) add("state", state.state);
    ["specialty", "employer"].forEach(function (k) { addList(k, state[k]); });
    if (state.sort && state.sort !== "posted") add("sort", state.sort);
    return parts.length ? "?" + parts.join("&") : "";
  }

  function activeCount(state) {
    var n = text(state.q) ? 1 : 0;
    LIST_GROUPS.forEach(function (k) { n += (state[k] || []).length; });
    if (state.state) n += 1;
    return n;
  }

  function moreCount(state) {
    var n = (state.role || []).length + (state.exp || []).length + (state.residence || []).length + (state.specialty || []).length + (state.employer || []).length;
    if (state.state) n += 1;
    return n;
  }

  function matches(job, state, cfg) {
    var q = text(state.q).toLowerCase();
    if (q) {
      // Search covers title, employer and the employer's Job ID (e.g. R1138680).
      var hay = (text(job.title) + " " + text(job.employer_name) + " " + text(job.source_job_id)).toLowerCase();
      if (hay.indexOf(q) === -1) return false;
    }
    if (state.license.length && !licenseMatches(job, state.license)) return false;
    if (state.tz.length && !timezoneMatches(job, state.tz)) return false;
    if (state.weekend.length && state.weekend.indexOf(weekendBucket(job)) === -1) return false;
    if (state.role.length && state.role.indexOf(text(job.role_family)) === -1) return false;
    if (state.exp.length && state.exp.indexOf(experienceBucket(job)) === -1) return false;
    if (state.residence.length && state.residence.indexOf(residenceKey(job)) === -1) return false;
    if (state.state && !stateMatches(job, state.state, cfg)) return false;
    if (state.specialty.length && state.specialty.indexOf(text(job.specialty)) === -1) return false;
    if (state.employer.length && state.employer.indexOf(text(job.employer_name)) === -1) return false;
    return true;
  }

  function filterJobs(jobs, state, cfg) {
    return (jobs || []).filter(function (j) { return matches(j, state, cfg || {}); });
  }

  function ts(v) {
    if (!v) return NaN;
    var t = Date.parse(v);
    return isNaN(t) ? NaN : t;
  }

  function cmpTimeDesc(a, b) {
    var na = isNaN(a), nb = isNaN(b);
    if (na && nb) return 0;
    if (na) return 1;
    if (nb) return -1;
    if (b !== a) return b - a;
    return 0;
  }

  // Same tie-break as the edge SSR sort: employer_name ASC -> source_job_id ASC.
  function cmpStrAsc(a, b) {
    var sa = a === null || a === undefined ? "" : String(a);
    var sb = b === null || b === undefined ? "" : String(b);
    return sa < sb ? -1 : (sa > sb ? 1 : 0);
  }

  function cmpJobTie(a, b) {
    var c = cmpStrAsc(a.employer_name, b.employer_name);
    if (c) return c;
    return cmpStrAsc(a.source_job_id, b.source_job_id);
  }

  function sortJobs(jobs, sort) {
    var list = (jobs || []).slice();
    if (sort === "posted") {
      list.sort(function (a, b) {
        var c = cmpTimeDesc(ts(a.posted_at), ts(b.posted_at));
        if (c) return c;
        var ua = licenseBucket(a) === "unclear" ? 1 : 0;
        var ub = licenseBucket(b) === "unclear" ? 1 : 0;
        if (ua !== ub) return ua - ub;
        c = cmpTimeDesc(ts(a.last_verified_at), ts(b.last_verified_at));
        if (c) return c;
        return cmpJobTie(a, b);
      });
    } else {
      list.sort(function (a, b) {
        var c = cmpTimeDesc(ts(a.last_verified_at), ts(b.last_verified_at));
        if (c) return c;
        c = cmpTimeDesc(ts(a.posted_at), ts(b.posted_at));
        if (c) return c;
        return cmpJobTie(a, b);
      });
    }
    return list;
  }

  // Fix 4: when a state filter yields zero results, check whether other active
  // filters would match time-zone-restricted roles (which name no states).
  function stateZeroTimezoneHint(jobs, state, cfg) {
    if (!state || !state.state) return null;
    var current = filterJobs(jobs, state, cfg || {});
    if (current.length) return null;
    var withoutState = {};
    Object.keys(state).forEach(function (k) { withoutState[k] = state[k]; });
    withoutState.state = "";
    var tzCount = filterJobs(jobs, withoutState, cfg || {}).filter(function (j) {
      return residenceKey(j) === "restricted_time_zones";
    }).length;
    if (!tzCount) return null;
    return { stateCode: state.state, tzCount: tzCount };
  }

  function timezoneRestrictedState(state) {
    var next = {};
    Object.keys(state || {}).forEach(function (k) {
      next[k] = Array.isArray(state[k]) ? state[k].slice() : state[k];
    });
    next.state = "";
    next.residence = ["restricted_time_zones"];
    return next;
  }

  function countBy(jobs, fn) {
    var map = {};
    (jobs || []).forEach(function (j) {
      var k = fn(j);
      if (k === null || k === undefined || k === "") return;
      map[k] = (map[k] || 0) + 1;
    });
    return map;
  }

  function enumOptions(jobs, fn, order, labels) {
    var counts = countBy(jobs, fn);
    var out = [];
    order.forEach(function (v) {
      if (counts[v]) out.push({ value: v, label: labels[v], count: counts[v] });
    });
    return out;
  }

  function timezoneOptions(jobs) {
    var counts = {};
    (jobs || []).forEach(function (j) {
      var info = timezoneInfo(j);
      var seen = {};
      [info.bucket].concat(info.buckets).forEach(function (k) {
        if (!k || seen[k]) return;
        seen[k] = true;
        counts[k] = (counts[k] || 0) + 1;
      });
    });
    var out = [];
    TIMEZONE_ORDER.forEach(function (v) {
      if (counts[v]) out.push({ value: v, label: TIMEZONE_LABELS[v], count: counts[v] });
    });
    return out;
  }

  function buildFilterOptions(jobs) {
    var specCounts = {};
    var empCounts = {};
    (jobs || []).forEach(function (j) {
      var sp = text(j.specialty);
      if (!isUnknown(sp)) specCounts[sp] = (specCounts[sp] || 0) + 1;
      var em = text(j.employer_name);
      if (em) empCounts[em] = (empCounts[em] || 0) + 1;
    });
    var spec = Object.keys(specCounts).sort(function (a, b) { return a.toLowerCase() < b.toLowerCase() ? -1 : (a.toLowerCase() > b.toLowerCase() ? 1 : 0); })
      .map(function (k) { return { value: k, label: k, count: specCounts[k] }; });
    var emp = Object.keys(empCounts).sort(function (a, b) { return a.toLowerCase() < b.toLowerCase() ? -1 : (a.toLowerCase() > b.toLowerCase() ? 1 : 0); })
      .map(function (k) { return { value: k, label: k, count: empCounts[k] }; });
    var baseCounts = {}, preferredCount = 0;
    (jobs || []).forEach(function (j) {
      var b = licenseBucket(j);
      baseCounts[b] = (baseCounts[b] || 0) + 1;
      if (compactPreferred(j)) preferredCount++;
    });
    var licenseOpts = [];
    LICENSE_ORDER.forEach(function (v) {
      var c = v === "preferred" ? preferredCount : (baseCounts[v] || 0);
      if (c) licenseOpts.push({ value: v, label: LICENSE_LABELS[v], count: c });
    });
    return {
      license: licenseOpts,
      tz: timezoneOptions(jobs),
      weekend: enumOptions(jobs, weekendBucket, WEEKEND_ORDER, WEEKEND_LABELS),
      role: enumOptions(jobs, function (j) { return text(j.role_family); }, ROLE_ORDER, ROLE_LABELS),
      exp: enumOptions(jobs, experienceBucket, EXPERIENCE_ORDER, EXPERIENCE_LABELS),
      residence: enumOptions(jobs, residenceKey, RESIDENCE_ORDER, RESIDENCE_LABELS),
      specialty: spec,
      employer: emp
    };
  }

  function questionsFor(job) {
    if (!job) return [];
    var out = [];
    var rule = licenseBucket(job);
    if (rule === "conflict") {
      out.push({ key: "license_conflict", text: "The posting contains conflicting license wording. Which RN license does this position actually require?" });
    } else if (rule === "unclear") {
      // Only ask when the base license requirement is actually unknown. A
      // posting that clearly accepts a single-state or Compact license does
      // not get a question that contradicts its own wording; "preferred" is
      // not a requirement and is never asked about as if it were one.
      out.push({ key: "license_unclear", text: "Does this position accept an active multistate RN license, or is a separate state license required?" });
    }
    if (residenceKey(job) === "not_stated") {
      out.push({ key: "residence", text: "Are there any state residency restrictions for this remote position?" });
    } else if (residenceKey(job) === "restricted_time_zones") {
      var rInfo = timezoneInfo(job);
      var rParts = [];
      if (rInfo.residenceText) rParts.push("live in " + rInfo.residenceText.split("/").join(", ") + " time zones");
      if (rInfo.shiftText) rParts.push("work shifts scheduled in " + rInfo.shiftText);
      var rText = rInfo.residenceText
        ? "Does this position require you to " + rParts.join(" and ") + "? Confirm the time-zone requirement with the employer."
        : "Which time zones (for example Central, Mountain or Pacific) does this position require you to work in?";
      out.push({ key: "residence_time_zone", text: rText });
    }
    if (weekendBucket(job) === "not_stated") {
      out.push({ key: "weekend", text: "Does this role require weekend shifts or on-call availability?" });
    }
    if (isUnknown(job.work_timezone) && timezoneInfo(job).bucket === "not_stated") {
      out.push({ key: "timezone", text: "Which time zone will this position work in?" });
    }
    if (isUnknown(job.shift_text)) {
      out.push({ key: "shift", text: "What are the typical shift hours for this position?" });
    }
    var expBucket = experienceBucket(job);
    if (expBucket === "see_requirements") {
      out.push({ key: "experience_paths", text: "The posting lists alternative or nested experience paths. Which experience requirements must this candidate meet?" });
    } else if (expBucket === "not_stated") {
      out.push({ key: "experience", text: "How many years of RN experience does this position require?" });
    }
    if (isUnknown(job.travel)) {
      out.push({ key: "travel", text: "Does this position require any travel?" });
    }
    if (isUnknown(job.patient_states)) {
      out.push({ key: "patient_states", text: "Are there any restrictions based on where patients are located?" });
    }
    if (isUnknown(job.salary_text)) {
      out.push({ key: "salary", text: "What is the compensation range for this position?" });
    }
    return out;
  }

  function chipLabel(state, group, value, stateNames) {
    if (group === "q") return "Search: " + text(state.q);
    if (group === "state") return "Residence wording: " + ((stateNames && stateNames[value]) || value);
    var maps = { license: LICENSE_LABELS, tz: TIMEZONE_LABELS, weekend: WEEKEND_LABELS, role: ROLE_LABELS, exp: EXPERIENCE_LABELS, residence: RESIDENCE_LABELS };
    if (maps[group]) return maps[group][value] || value;
    return value;
  }

  var ROLE_LOCKS = ["utilization_review", "case_management", "telephone_triage"];

  function normalizeRoleLock(value) {
    var v = text(value);
    return ROLE_LOCKS.indexOf(v) !== -1 ? v : "";
  }

  function filterByRoleLock(list, roleLock) {
    var lock = normalizeRoleLock(roleLock);
    var arr = Array.isArray(list) ? list : [];
    if (!lock) return arr.slice();
    return arr.filter(function (j) { return j && j.role_family === lock; });
  }

  var api = {
    LICENSE_LABELS: LICENSE_LABELS, TIMEZONE_LABELS: TIMEZONE_LABELS, WEEKEND_LABELS: WEEKEND_LABELS,
    RESIDENCE_LABELS: RESIDENCE_LABELS, EXPERIENCE_LABELS: EXPERIENCE_LABELS, ROLE_LABELS: ROLE_LABELS,
    JOB_RULE_LABELS: JOB_RULE_LABELS, ALL_STATE_CODES: ALL_STATE_CODES,
    ROLE_LOCKS: ROLE_LOCKS, normalizeRoleLock: normalizeRoleLock, filterByRoleLock: filterByRoleLock,
    isUnknown: isUnknown, jobValue: jobValue, formatDay: formatDay,
    formatTimestampUtc: formatTimestampUtc, formatDatePrecision: formatDatePrecision,
    quickFilterSpec: quickFilterSpec, quickStateOptions: quickStateOptions, compareSummary: compareSummary,
    licenseBucket: licenseBucket, compactPreferred: compactPreferred, jobRuleLabel: jobRuleLabel,
    mentionsCompact: mentionsCompact, cardFields: cardFields,
    preferredLabel: preferredLabel, licenseMatches: licenseMatches, timezoneBucket: timezoneBucket,
    timezoneInfo: timezoneInfo, timezoneBuckets: timezoneBuckets, timezoneMatches: timezoneMatches,
    weekendBucket: weekendBucket, weekendText: weekendText, residenceKey: residenceKey,
    residenceText: residenceText, residenceShort: residenceShort, residenceSummary: residenceSummary,
    minYears: minYears, minYearsForJob: minYearsForJob,
    analyzeExperienceText: analyzeExperienceText, analyzeExperienceDetail: analyzeExperienceDetail,
    experienceBucket: experienceBucket, experienceLabel: experienceLabel, experienceCardLabel: experienceCardLabel, scheduleShort: scheduleShort,
    allowedStatesFor: allowedStatesFor, stateMatches: stateMatches, residenceStructured: residenceStructured,
    RESIDENCE_SCOPE_LABELS: RESIDENCE_SCOPE_LABELS, RESIDENCE_STATUS_LABELS: RESIDENCE_STATUS_LABELS,
    defaultState: defaultState, parseQuery: parseQuery, toQuery: toQuery,
    hasQParam: hasQParam, stripQParam: stripQParam, storeView: storeView, loadStoredView: loadStoredView,
    normalizeViewPath: normalizeViewPath, viewKeyFor: viewKeyFor,
    activeCount: activeCount, moreCount: moreCount, matches: matches, filterJobs: filterJobs,
    stateZeroTimezoneHint: stateZeroTimezoneHint, timezoneRestrictedState: timezoneRestrictedState,
    sortJobs: sortJobs, buildFilterOptions: buildFilterOptions, questionsFor: questionsFor,
    chipLabel: chipLabel, domIdFor: domIdFor, licenseStatesFor: licenseStatesFor,
    slugPart: slugPart, jobSlug: jobSlug, jobDetailPath: jobDetailPath,
    cleanExpandedIds: cleanExpandedIds, buildStoredView: buildStoredView, sanitizeStoredView: sanitizeStoredView,
    cleanCompareIds: cleanCompareIds, toggleCompareId: toggleCompareId
  };

  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root) root.CompactRnJobs = api;

  // -------------------------------------------------------------------------
  // Browser UI (only when a page with [data-jobs-browser] exists)
  // -------------------------------------------------------------------------
  if (typeof document === "undefined") return;
  if (root && root.__COMPACT_RN_NO_BOOT__) return;

  function boot() {
    var browser = document.querySelector ? document.querySelector("[data-jobs-browser]") : null;
    if (!browser) return;

    var mode = browser.getAttribute("data-jobs-mode") || "live";
    var live = mode === "live";
    var roleLock = normalizeRoleLock(browser.getAttribute("data-jobs-role-lock"));
    var core = root.CompactJobsValidity;
    var cfg = { nlcActiveStates: [], states: [] };
    var stateNames = {};
    var stateSlugs = {};
    try {
      var cfgEl = document.querySelector("[data-jobs-config]");
      var parsed = JSON.parse(cfgEl ? cfgEl.textContent : "{}") || {};
      cfg.nlcActiveStates = Array.isArray(parsed.nlcActiveStates) ? parsed.nlcActiveStates : [];
      cfg.states = Array.isArray(parsed.states) ? parsed.states : [];
      cfg.states.forEach(function (s) { stateNames[s.code] = s.name; stateSlugs[s.code] = s.slug; });
    } catch (e) { /* defaults */ }

    var els = {
      list: browser.querySelector("[data-jobs-list]"),
      state: browser.querySelector("[data-jobs-state]"),
      count: browser.querySelector("[data-jobs-count]"),
      summary: document.querySelector("[data-jobs-summary]"),
      active: browser.querySelector("[data-jobs-active]"),
      fields: browser.querySelector("[data-jobs-filter-fields]"),
      form: browser.querySelector("[data-jobs-filters]"),
      toggle: browser.querySelector("[data-jobs-filter-toggle]"),
      badge: browser.querySelector("[data-jobs-filter-badge]"),
      search: browser.querySelector("[data-jobs-search]"),
      sort: browser.querySelector("[data-jobs-sort]"),
      clearAll: browser.querySelector("[data-jobs-clear-all]"),
      done: browser.querySelector("[data-jobs-filter-done]"),
      quick: browser.querySelector("[data-jobs-quick-filters]"),
      compareBar: browser.querySelector("[data-jobs-compare-bar]"),
      comparePanel: browser.querySelector("[data-jobs-compare-panel]"),
      compareStatus: browser.querySelector("[data-jobs-compare-status]")
    };

    var initialSearch = root.location ? root.location.search : "";
    var filterState = parseQuery(initialSearch);
    if (roleLock) filterState.role = [];
    // Legacy ?q= links: apply the free-text search once, then immediately strip
    // q from the address bar (keeping controlled enum params) so the query never
    // lingers in the URL, browser history or same-origin Referer headers.
    if (hasQParam(initialSearch)) {
      try {
        if (root.history && root.history.replaceState) {
          var cleanSearch = stripQParam(initialSearch);
          var cleanHash = (root.location && root.location.hash) ? root.location.hash : "";
          root.history.replaceState(root.history.state || null, "", (root.location.pathname || "/") + cleanSearch + cleanHash);
        }
      } catch (e) { /* history unavailable */ }
    }
    var jobs = [];
    var expanded = {};
    var options = null;
    var controlsBuilt = false;
    var controlsSig = "";
    var dataReady = false;
    var lastPayload = null;
    var inflight = false;
    var inflightController = null;
    var requestSeq = 0;
    var lastFetchAt = 0;
    var restoredView = false;
    var refreshTimer = null;
    var expiryTimer = null;
    var searchTimer = null;
    var lastRevalidateAt = 0;
    var panelOpen = false;
    var compareIds = [];
    var comparePanelOpen = false;
    var compareNotice = "";
    var ttlMs = 48 * 3600 * 1000;
    var refreshMs = 5 * 60 * 1000;
    var timeoutMs = 10000;
    // Edge SSR hydration: when the server already rendered [data-ssr="1"] cards,
    // keep them visible during the first fetch instead of flashing an empty list
    // — unless the URL carries controlled view params, in which case the SSR
    // cards (rendered for the default view) must be hidden until the client has
    // applied the filters/sort from the URL.
    var ssrCardsPresent = !!(els.list && typeof els.list.querySelector === "function" && els.list.querySelector('[data-ssr="1"]'));
    if (live && ssrCardsPresent) {
      var initialQuery = "";
      try { initialQuery = toQuery(filterState); } catch (e) { initialQuery = ""; }
      if (initialQuery) {
        try { els.list.textContent = ""; } catch (e) { /* ignore */ }
        ssrCardsPresent = false;
      }
    }

    // While the first live payload is in flight the filter controls are marked
    // busy and disabled so a click can never be lost against an empty state.
    function setFiltersBusy(busy) {
      if (!browser) return;
      try {
        if (busy) browser.setAttribute("aria-busy", "true");
        else if (browser.removeAttribute) browser.removeAttribute("aria-busy");
      } catch (e) { /* ignore */ }
      var controls = [];
      if (els.search) controls.push(els.search);
      if (els.sort) controls.push(els.sort);
      if (els.toggle) controls.push(els.toggle);
      if (els.form && typeof els.form.querySelectorAll === "function") {
        var found = els.form.querySelectorAll("input, select, button");
        Array.prototype.forEach.call(found, function (c) { controls.push(c); });
      }
      controls.forEach(function (c) {
        try { c.disabled = !!busy; } catch (e2) { /* ignore */ }
      });
    }

    function nowMs() { return Date.now(); }

    // Wave 2 (#09): helpers for the mobile bottom compare bar and panel scroll.
    function toggleClass(el, name, on) {
      try {
        if (!el) return;
        if (el.classList && typeof el.classList.toggle === "function") { el.classList.toggle(name, !!on); return; }
        var cur = String(el.className || "").split(/\s+/).filter(function (x) { return !!x; });
        var idx = cur.indexOf(name);
        if (on && idx === -1) cur.push(name);
        if (!on && idx !== -1) cur.splice(idx, 1);
        el.className = cur.join(" ");
      } catch (e) { /* ignore */ }
    }

    function scrollComparePanelIntoView() {
      try {
        var panel = els.comparePanel;
        if (!panel || panel.hidden) return;
        if (typeof panel.getBoundingClientRect !== "function") return;
        var rect = panel.getBoundingClientRect();
        if (!rect || typeof rect.top !== "number" || typeof rect.height !== "number") return;
        var headerBottom = 0;
        try {
          var header = document.querySelector ? document.querySelector(".site-header") : null;
          if (header && typeof header.getBoundingClientRect === "function") {
            var hr = header.getBoundingClientRect();
            if (hr && typeof hr.bottom === "number" && hr.bottom > 0) headerBottom = hr.bottom;
          }
        } catch (e1) { /* ignore */ }
        var safeTop = Math.max(headerBottom, 58) + 12;
        var viewH = root.innerHeight || 0;
        if (rect.top >= safeTop && (!viewH || rect.bottom <= viewH || rect.top < viewH)) return;
        var currentY = typeof root.scrollY === "number" ? root.scrollY : (root.pageYOffset || 0);
        var target = Math.max(0, Math.round(currentY + rect.top - safeTop));
        if (typeof root.scrollTo === "function") {
          try { root.scrollTo({ top: target, left: 0, behavior: "instant" }); }
          catch (e2) { root.scrollTo(0, target); }
          return;
        }
        if (typeof panel.scrollIntoView === "function") panel.scrollIntoView({ block: "start" });
      } catch (e) { /* ignore */ }
    }

    function h(tag, attrs, kids) {
      var n = document.createElement(tag);
      if (attrs) {
        Object.keys(attrs).forEach(function (k) {
          var v = attrs[k];
          if (v === null || v === undefined || v === false) return;
          if (k === "class") n.className = v;
          else if (k === "text") n.textContent = String(v);
          else if (k === "hidden") { if (v) n.hidden = true; }
          else n.setAttribute(k, v === true ? "" : String(v));
        });
      }
      (kids || []).forEach(function (c) {
        if (c === null || c === undefined) return;
        if (typeof c === "string") n.appendChild(document.createTextNode(c));
        else n.appendChild(c);
      });
      return n;
    }

    function clearExpiry() {
      if (expiryTimer) { clearTimeout(expiryTimer); expiryTimer = null; }
    }

    function safeHttpsUrl(u) {
      if (typeof u !== "string" || !u) return null;
      try {
        var p = new URL(u);
        if (p.protocol !== "https:") return null;
        return p.href;
      } catch (e) { return null; }
    }

    function extend(a, b) {
      var out = {};
      [a, b].forEach(function (o) {
        if (o && typeof o === "object") Object.keys(o).forEach(function (k) { out[k] = o[k]; });
      });
      return out;
    }

    // ---- state box --------------------------------------------------------
    function showState(kind, title, body, actions) {
      if (!els.state) return;
      if (kind !== "loading") browser.classList.remove("is-live-loading");
      els.state.hidden = false;
      els.state.setAttribute("data-state", kind);
      els.state.className = "jobs-state" + (kind === "unavailable" || kind === "timeout" ? " is-error" : "") + (kind === "empty" ? " is-empty" : "");
      els.state.textContent = "";
      els.state.appendChild(h("h2", { class: "jobs-state-title", text: title }));
      if (body) els.state.appendChild(h("p", { class: "jobs-state-body", text: body }));
      if (actions && actions.length) {
        var wrap = h("div", { class: "jobs-state-actions" });
        actions.forEach(function (a) {
          if (a.href) {
            wrap.appendChild(h("a", { class: "btn btn-outline", href: a.href, text: a.label }));
          } else {
            var attrs = { class: "btn " + (a.action === "clear" ? "btn-teal" : "btn-outline"), type: "button", text: a.label };
            if (a.action === "retry") attrs["data-jobs-retry"] = "";
            if (a.action === "clear") attrs["data-jobs-clear-filters"] = "";
            if (a.action === "tz-openings") attrs["data-jobs-show-tz-openings"] = "";
            wrap.appendChild(h("button", attrs));
          }
        });
        els.state.appendChild(wrap);
      }
    }

    function hideState() {
      if (!els.state) return;
      els.state.hidden = true;
      els.state.setAttribute("data-state", "ok");
      els.state.className = "jobs-state";
      els.state.textContent = "";
    }

    function setSupplyVisible(visible) {
      if (visible) browser.classList.remove("is-empty-supply");
      else browser.classList.add("is-empty-supply");
    }

    // ---- summary / count / chips -----------------------------------------
    function updateSummary(valid) {
      if (!els.summary) return;
      if (els.summary.getAttribute("data-static") === "1") return;
      if (!live) return;
      if (!dataReady) { els.summary.textContent = "Verified openings load in your browser. Each role is shown only after a current validity check."; return; }
      if (valid && valid.length) {
        var emps = {};
        var latest = 0;
        valid.forEach(function (j) {
          emps[text(j.employer_id) || text(j.employer_name)] = true;
          var t = Date.parse(j.last_verified_at || "");
          if (!isNaN(t) && t > latest) latest = t;
        });
        var n = valid.length;
        var m = Object.keys(emps).length;
        els.summary.textContent = n + " verified opening" + (n === 1 ? "" : "s") + " from " + m + " employer" + (m === 1 ? "" : "s") +
          (latest ? " \u00b7 Most recently verified " + formatTimestampUtc(new Date(latest).toISOString()) : "");
      } else {
        els.summary.textContent = "No verified openings right now.";
      }
    }

    function renderCount(shown, total) {
      if (!els.count) return;
      if (shown === null) { els.count.textContent = ""; return; }
      if (!live) {
        els.count.textContent = "Showing " + shown + " of " + total + " research examples";
      } else {
        els.count.textContent = "Showing " + shown + " of " + total + " verified opening" + (total === 1 ? "" : "s");
      }
    }

    function hideActive() {
      if (!els.active) return;
      els.active.hidden = true;
      els.active.textContent = "";
    }

    function renderActive() {
      if (!els.active) return;
      els.active.textContent = "";
      var n = activeCount(filterState);
      if (!n) { els.active.hidden = true; return; }
      els.active.hidden = false;
      els.active.appendChild(h("span", { class: "jobs-active-label", text: n + " active filter" + (n === 1 ? "" : "s") + ":" }));
      function chip(group, value) {
        var label = chipLabel(filterState, group, value, stateNames);
        var btn = h("button", { type: "button", class: "rn-chip-x", "data-remove-filter": "", "data-group": group, "data-value": value, "aria-label": "Remove filter: " + label, text: "\u00d7" });
        els.active.appendChild(h("span", { class: "rn-chip" }, [h("span", { text: label }), btn]));
      }
      if (text(filterState.q)) chip("q", filterState.q);
      ["license", "tz", "weekend", "role", "exp", "residence"].forEach(function (g) {
        filterState[g].forEach(function (v) { chip(g, v); });
      });
      if (filterState.state) chip("state", filterState.state);
      ["specialty", "employer"].forEach(function (g) {
        filterState[g].forEach(function (v) { chip(g, v); });
      });
    }

    function updateBadges() {
      var n = activeCount(filterState);
      if (els.badge) {
        els.badge.textContent = n ? String(n) : "";
        els.badge.hidden = !n;
      }
      if (els.clearAll) els.clearAll.hidden = !n;
      var more = browser.querySelector("[data-jobs-more-count]");
      if (more) more.textContent = moreCount(filterState) ? " (" + moreCount(filterState) + ")" : "";
    }

    // ---- filter controls --------------------------------------------------
    function fieldset(group, legend, items) {
      var opts = h("div", { class: "rn-options" + (items.length > 6 ? " rn-options-scroll" : "") });
      items.forEach(function (it) {
        var input = h("input", { type: "checkbox", "data-filter": group, value: it.value });
        if (filterState[group].indexOf(it.value) !== -1) input.checked = true;
        opts.appendChild(h("label", { class: "rn-check" }, [
          input,
          h("span", { class: "rn-check-text", text: it.label }),
          h("span", { class: "rn-check-count", text: String(it.count) })
        ]));
      });
      return h("fieldset", { class: "rn-filter", "data-filter-group": group }, [h("legend", { text: legend }), opts]);
    }

    function optionsSig(opts) {
      try { return JSON.stringify(opts); } catch (e) { return ""; }
    }

    function buildControls() {
      if (!els.fields) return;
      var prevMore = els.fields.querySelector("[data-jobs-more]");
      var wasOpen = !!(prevMore && prevMore.open);
      els.fields.textContent = "";
      var roleField = roleLock ? null : fieldset("role", GROUP_LABELS.role, options.role);
      var firstRow = h("div", { class: "rn-filter-row" }, [
        fieldset("license", GROUP_LABELS.license, options.license),
        fieldset("tz", GROUP_LABELS.tz, options.tz),
        fieldset("weekend", GROUP_LABELS.weekend, options.weekend)
      ]);
      els.fields.appendChild(firstRow);
      els.fields.appendChild(h("p", {
        class: "rn-filter-hint rn-license-hint",
        text: "Compact accepted = multistate license is accepted as an option; Compact required = employer states an active compact license is required."
      }));

      var stateSel = h("select", { id: "rn-state-filter", "data-filter-state": "" }, [h("option", { value: "", text: "Any state" })]);
      cfg.states.forEach(function (s) {
        var opt = h("option", { value: s.code, text: s.name });
        if (filterState.state === s.code) opt.selected = true;
        stateSel.appendChild(opt);
      });
      var stateField = h("div", { class: "rn-filter rn-field" }, [
        h("label", { for: "rn-state-filter", text: "State you live in (matches employer residence wording only)" }),
        stateSel,
        h("p", { class: "rn-filter-hint", text: "Regional and commuting limits on a job still apply. This filter does not confirm your eligibility." })
      ]);

      var moreFields = [];
      if (roleField) moreFields.push(roleField);
      moreFields.push(
        fieldset("exp", GROUP_LABELS.exp, options.exp),
        fieldset("residence", GROUP_LABELS.residence, options.residence),
        stateField,
        fieldset("specialty", GROUP_LABELS.specialty, options.specialty),
        fieldset("employer", GROUP_LABELS.employer, options.employer)
      );
      var moreGrid = h("div", { class: "rn-more-grid" }, moreFields);
      var more = h("details", { class: "rn-more", "data-jobs-more": "" }, [
        h("summary", {}, ["More filters", h("span", { class: "rn-more-count", "data-jobs-more-count": "" })]),
        moreGrid
      ]);
      if (wasOpen) more.open = true;
      els.fields.appendChild(more);
      controlsBuilt = true;
      controlsSig = optionsSig(options);
    }

    function syncControls() {
      if (els.search) els.search.value = filterState.q;
      if (els.sort) els.sort.value = filterState.sort;
      if (!els.fields) return;
      var boxes = els.fields.querySelectorAll("input[data-filter]");
      Array.prototype.forEach.call(boxes, function (box) {
        var g = box.getAttribute("data-filter");
        box.checked = filterState[g] && filterState[g].indexOf(box.value) !== -1;
      });
      var sel = els.fields.querySelector("[data-filter-state]");
      if (sel) sel.value = filterState.state;
      updateBadges();
    }

    // ---- quick filters (always visible when supply exists) ----------------
    function buildQuickFilters(valid) {
      if (!els.quick) return;
      els.quick.textContent = "";
      // Role switching lives in the role tabs and All filters; the hub quick
      // row only carries complementary chips (license, weekend).
      var specs = quickFilterSpec(options || {}).filter(function (sp) { return sp.group !== "role"; });
      specs.forEach(function (sp) {
        els.quick.appendChild(h("button", {
          type: "button",
          class: "rn-quick-btn",
          "data-quick-filter": "",
          "data-quick-group": sp.group,
          "data-quick-value": sp.value,
          "aria-pressed": "false",
          text: sp.label
        }));
      });
      var states = quickStateOptions(valid || [], cfg, cfg.states);
      if (states.length) {
        var sel = h("select", { id: "rn-quick-state", "data-quick-state": "" }, [h("option", { value: "", text: "Any state" })]);
        states.forEach(function (s) {
          sel.appendChild(h("option", { value: s.value, text: s.label }));
        });
        els.quick.appendChild(h("label", { class: "rn-quick-state", for: "rn-quick-state" }, [
          h("span", { class: "rn-quick-state-label", text: "State you live in" }),
          sel
        ]));
      } else {
        els.quick.appendChild(h("span", { class: "rn-quick-state rn-quick-state-empty", text: "State you live in: no state matches current listing wording" }));
      }
    }

    function syncQuickFilters() {
      if (!els.quick) return;
      var btns = els.quick.querySelectorAll("[data-quick-filter]");
      Array.prototype.forEach.call(btns, function (btn) {
        var g = btn.getAttribute("data-quick-group");
        var v = btn.getAttribute("data-quick-value");
        var on = !!(filterState[g] && filterState[g].indexOf(v) !== -1);
        btn.setAttribute("aria-pressed", on ? "true" : "false");
      });
      var sel = els.quick.querySelector("[data-quick-state]");
      if (sel) sel.value = filterState.state || "";
    }

    function toggleQuick(group, value) {
      if (!group || !value || !filterState[group]) return;
      var arr = filterState[group];
      var idx = arr.indexOf(value);
      if (idx === -1) arr.push(value);
      else filterState[group] = arr.filter(function (x) { return x !== value; });
      applyAndSync(true);
    }

    // ---- compare up to 3 roles (session-only, no new storage key) ---------
    function jobByDomId(list, id) {
      for (var i = 0; i < list.length; i++) {
        if (domIdFor(list[i]) === id) return list[i];
      }
      return null;
    }

    function compareLabel(job) {
      var emp = text(job.employer_name) || text(job.employer_id);
      var sid = text(job.source_job_id);
      return sid ? emp + " \u00b7 " + sid : emp;
    }

    function syncCompareButtons() {
      if (!els.list) return;
      var btns = els.list.querySelectorAll("[data-job-compare]");
      Array.prototype.forEach.call(btns, function (btn) {
        var on = compareIds.indexOf(btn.getAttribute("data-job-compare")) !== -1;
        btn.setAttribute("aria-pressed", on ? "true" : "false");
        btn.textContent = on ? "In compare" : "Compare";
      });
    }

    function setCompareNotice(msg) {
      compareNotice = msg || "";
      if (!els.compareStatus) return;
      els.compareStatus.textContent = compareNotice;
      els.compareStatus.hidden = !compareNotice;
    }

    function removeCompare(id, restoreFocus) {
      var active = document.activeElement;
      var scope = active && active.closest ? active.closest("[data-jobs-compare-bar], [data-jobs-compare-panel]") : null;
      var siblings = scope ? scope.querySelectorAll("[data-compare-remove]") : [];
      var idx = -1;
      for (var i = 0; i < siblings.length; i++) {
        if (siblings[i].getAttribute("data-compare-remove") === id) { idx = i; break; }
      }
      compareIds = compareIds.filter(function (x) { return x !== id; });
      if (compareIds.length < 2) comparePanelOpen = false;
      setCompareNotice("");
      syncCompareButtons();
      saveView();
      renderCompare();
      if (restoreFocus === false) return;
      var bar = els.compareBar;
      var panel = els.comparePanel;
      var remaining = (scope === panel && panel && !panel.hidden ? panel.querySelectorAll("[data-compare-remove]") : []);
      if (!remaining.length && bar && !bar.hidden) remaining = bar.querySelectorAll("[data-compare-remove]");
      if (remaining.length) {
        remaining[Math.min(Math.max(idx, 0), remaining.length - 1)].focus();
        return;
      }
      var clearBtn = bar && !bar.hidden ? bar.querySelector("[data-compare-clear]") : null;
      if (clearBtn) { clearBtn.focus(); return; }
      var openBtn = bar && !bar.hidden ? bar.querySelector("[data-compare-open]") : null;
      if (openBtn) { openBtn.focus(); return; }
      if (els.toggle && els.toggle.focus) els.toggle.focus();
    }

    function clearCompare() {
      var active = document.activeElement;
      var inCompare = !!(active && (
        (els.compareBar && els.compareBar.contains && els.compareBar.contains(active)) ||
        (els.comparePanel && els.comparePanel.contains && els.comparePanel.contains(active))
      ));
      compareIds = [];
      comparePanelOpen = false;
      setCompareNotice("");
      syncCompareButtons();
      saveView();
      renderCompare();
      var now = document.activeElement;
      if (inCompare || !now || now === document.body) {
        if (els.toggle && els.toggle.focus) els.toggle.focus();
        else if (els.search && els.search.focus) els.search.focus();
      }
    }

    function buildCompareTable(selected) {
      var wrap = h("div", { class: "jobs-compare-scroll" });
      var table = h("table", { class: "jobs-compare-table" });
      var thead = h("thead");
      var headRow = h("tr");
      headRow.appendChild(h("th", { scope: "col", class: "jobs-compare-rowlabel", text: "Field" }));
      selected.forEach(function (item) {
        var job = item.job;
        var th = h("th", { scope: "col", class: "jobs-compare-colhead" });
        th.appendChild(h("span", { class: "jobs-compare-title", text: text(job.title) || "Untitled role" }));
        th.appendChild(h("span", { class: "jobs-compare-sub", text: compareLabel(job) }));
        th.appendChild(h("button", {
          type: "button",
          class: "jobs-compare-col-remove",
          "data-compare-remove": item.id,
          "aria-label": "Remove " + compareLabel(job) + " from compare",
          text: "Remove"
        }));
        headRow.appendChild(th);
      });
      thead.appendChild(headRow);
      table.appendChild(thead);
      var tbody = h("tbody");
      var summaries = selected.map(function (item) { return compareSummary(item.job, cfg); });
      var rowsMeta = summaries[0] || [];
      rowsMeta.forEach(function (meta, idx) {
        var tr = h("tr");
        tr.appendChild(h("th", { scope: "row", text: meta.label }));
        selected.forEach(function (item, colIdx) {
          var row = summaries[colIdx][idx];
          var td = h("td");
          td.appendChild(h("span", { class: row.extra ? "jobs-compare-main" : "", text: row.value }));
          if (row.extra) td.appendChild(h("span", { class: "jobs-compare-extra", text: row.extra }));
          tr.appendChild(td);
        });
        tbody.appendChild(tr);
      });
      if (live) {
        var linkRow = h("tr");
        linkRow.appendChild(h("th", { scope: "row", text: "Official posting" }));
        selected.forEach(function (item) {
          var td = h("td");
          var safe = safeHttpsUrl(item.job.canonical_url) || safeHttpsUrl(item.job.apply_url);
          if (safe) td.appendChild(h("a", { href: safe, target: "_blank", rel: "noopener noreferrer nofollow", "data-external": "", text: "Open official posting" }));
          else td.appendChild(h("span", { text: "Not stated" }));
          linkRow.appendChild(td);
        });
        tbody.appendChild(linkRow);
      }
      table.appendChild(tbody);
      wrap.appendChild(table);
      return h("div", { class: "jobs-compare-body" }, [
        h("h3", { class: "jobs-compare-heading", tabindex: "-1", "data-compare-heading": "", text: "Side-by-side comparison" }),
        wrap
      ]);
    }

    function focusCompareHeading() {
      try {
        var panel = els.comparePanel;
        if (!panel || panel.hidden) return;
        var heading = panel.querySelector ? panel.querySelector("[data-compare-heading]") : null;
        if (heading && typeof heading.focus === "function") {
          try { heading.focus({ preventScroll: true }); } catch (e1) { heading.focus(); }
        }
      } catch (e) { /* ignore */ }
    }

    function focusCompareOpener() {
      try {
        var bar = els.compareBar;
        if (!bar || bar.hidden) return;
        var opener = bar.querySelector ? bar.querySelector("[data-compare-open]") : null;
        if (opener && typeof opener.focus === "function") opener.focus();
      } catch (e) { /* ignore */ }
    }

    function renderCompare() {
      var valid = validJobs();
      var selected = [];
      compareIds.forEach(function (id) {
        var job = jobByDomId(valid, id);
        if (job) selected.push({ id: id, job: job });
      });
      if (els.compareBar) {
        els.compareBar.textContent = "";
        if (selected.length) {
          els.compareBar.hidden = false;
          els.compareBar.appendChild(h("span", { class: "jobs-compare-count", text: "Compare (" + selected.length + "/3)" }));
          var chips = h("div", { class: "jobs-compare-chips" });
          selected.forEach(function (item) {
            var label = compareLabel(item.job);
            chips.appendChild(h("span", { class: "jobs-compare-chip" }, [
              h("span", { class: "jobs-compare-chip-label", text: label }),
              h("button", { type: "button", class: "jobs-compare-chip-x", "data-compare-remove": item.id, "aria-label": "Remove " + label + " from compare", text: "\u00d7" })
            ]));
          });
          els.compareBar.appendChild(chips);
          var actions = h("div", { class: "jobs-compare-actions" });
          actions.appendChild(h("button", {
            type: "button",
            class: "btn btn-outline jobs-compare-open",
            "data-compare-open": "",
            "aria-expanded": (comparePanelOpen && selected.length >= 2) ? "true" : "false",
            "aria-controls": "jobs-compare-panel",
            text: "Compare side by side"
          }));
          actions.appendChild(h("button", { type: "button", class: "jobs-compare-clear", "data-compare-clear": "", text: "Clear compare" }));
          els.compareBar.appendChild(actions);
          if (comparePanelOpen && selected.length < 2) comparePanelOpen = false;
        } else {
          els.compareBar.hidden = true;
        }
        toggleClass(browser, "has-compare-bar", selected.length > 0);
      }
      if (els.comparePanel) {
        els.comparePanel.id = "jobs-compare-panel";
        els.comparePanel.textContent = "";
        if (comparePanelOpen && selected.length >= 2) {
          els.comparePanel.hidden = false;
          els.comparePanel.appendChild(buildCompareTable(selected));
        } else {
          els.comparePanel.hidden = true;
        }
      }
    }

    function applyStoredCompare(v) {
      compareIds = [];
      if (!v || !Array.isArray(v.compare) || !v.compare.length) return;
      compareIds = cleanCompareIds(v.compare, validJobs());
    }

    // ---- job cards --------------------------------------------------------
    // Multiple "Not stated" fields in one block collapse into a single compact
    // row listing the unanswered field names, instead of repeating "Not stated"
    // down the whole detail grid.
    function dl(rows) {
      var node = h("dl", { class: "rn-dl" });
      var real = [];
      var missing = [];
      (rows || []).forEach(function (r) {
        if (!r) return;
        if (r[1] === "Not stated") { missing.push(r[0]); return; }
        real.push(r);
      });
      if (missing.length > 1) real.push(["Not stated by the employer", missing.join(", ")]);
      else if (missing.length === 1) real.push([missing[0], "Not stated"]);
      real.forEach(function (r) {
        var dd = h("dd");
        if (typeof r[1] === "string") dd.textContent = r[1];
        else if (r[1]) dd.appendChild(r[1]);
        node.appendChild(h("div", { class: "rn-dl-row" }, [h("dt", { text: r[0] }), dd]));
      });
      return node;
    }

    function quoteBlock(label, textValue) {
      return h("div", { class: "rn-quote-wrap" }, [
        h("p", { class: "rn-quote-label", text: label }),
        h("blockquote", { class: "job-quote rn-quote", text: textValue })
      ]);
    }

    function section(title, kids) {
      return h("section", { class: "rn-detail-block" }, [h("h4", { text: title })].concat(kids || []));
    }

    function linkOrNull(url, label) {
      var safe = safeHttpsUrl(url);
      if (!safe) return null;
      return h("a", { href: safe, target: "_blank", rel: "noopener noreferrer nofollow", text: label });
    }

    function buildDetail(job, domId) {
      var detail = h("div", { class: "rn-job-detail", id: domId, "data-job-detail": "" });
      var rule = licenseBucket(job);
      var sample = !live;
      var verifiedStamp = formatTimestampUtc(job.last_verified_at);

      // 9.1 License requirements — base conclusion and preferred flag are
      // shown independently so an accepted + preferred role keeps both facts.
      var licenseKids = [
        dl([
          ["Compact requirement", jobRuleLabel(job)],
          ["Compact preferred", compactPreferred(job) ? "Yes \u2014 listed as preferred, not required" : "No"],
          ["Specified licenses", jobValue(job.specified_licenses, "Not stated")],
          ["Conflicting wording", job.compact_conflict ? "Yes \u2014 verify with the employer before applying" : "No"]
        ])
      ];
      if (job.license_evidence_short) licenseKids.push(quoteBlock("Employer license wording (short quote)", job.license_evidence_short));
      if (job.rn_evidence_short && job.rn_evidence_short !== job.license_evidence_short) {
        licenseKids.push(quoteBlock("RN qualification wording (short quote)", job.rn_evidence_short));
      }
      if (rule === "unclear" || rule === "conflict") {
        licenseKids.push(h("p", { class: "rn-detail-note", text: "The posting does not clearly state whether an active multistate license is required. Confirm the license requirement with the employer before applying." }));
      } else if (compactPreferred(job)) {
        licenseKids.push(h("p", { class: "rn-detail-note", text: "A Compact license is listed as preferred, not required. The base requirement above is shown as stated by the employer." }));
      }

      // 9.2 Location and residency (structured wording, limits kept explicit)
      var resInfo = residenceStructured(job);
      var resAllowed = allowedStatesFor(job, cfg);
      var tzInfo = timezoneInfo(job);
      var resCodesText = resAllowed.status === "parsed" && resAllowed.states.length ? resAllowed.states.join(", ") : "Not stated";
      var resExcludedText = resInfo.excluded.length ? resInfo.excluded.join(", ") : "None stated";
      var resLimitText = resInfo.restrictions || "None stated";
      var resEvidenceText = resInfo.evidence || "Not stated";
      if (!resInfo.evidence && residenceKey(job) === "restricted_time_zones") {
        resEvidenceText = jobValue(job.shift_text, "") || jobValue(job.work_timezone, "Not stated");
      }
      var shift = jobValue(job.shift_text, "");
      var workTzDisplay = jobValue(job.work_timezone,
        (tzInfo.bucket !== "not_stated" && tzInfo.bucket !== "other")
          ? timezoneShiftLabel(tzInfo)
          : (shift ? "Time zone not stated" : "Not stated"));
      var locationKids = [
        dl([
          ["Original posting location", jobValue(job.location_label, "Not stated")],
          ["Residency requirement", residenceText(job)],
          ["Residence time zones named", tzInfo.residenceText || "Not stated"],
          ["What the residence wording covers", RESIDENCE_SCOPE_LABELS[resInfo.scope] || RESIDENCE_SCOPE_LABELS.unknown],
          ["States allowed by wording", resCodesText],
          ["Excluded states", resExcludedText],
          ["Regional or commuting limit", resLimitText],
          ["Residence wording (original)", resEvidenceText],
          ["Work time zone", workTzDisplay],
          ["Travel", jobValue(job.travel, "Not stated")],
          ["Patient or service area", jobValue(job.patient_states, "Not stated")]
        ]),
        h("p", { class: "rn-detail-note", text: "The posting location label is not a residency requirement, and remote does not mean the employer accepts applicants from every state." })
      ];
      if (resInfo.restrictions) {
        locationKids.push(h("p", { class: "rn-detail-note", text: "This role is limited to the stated area or commuting distance; matching a state filter does not mean every resident of that state can apply." }));
      }
      if (resInfo.status === "ambiguous") {
        locationKids.push(h("p", { class: "rn-detail-note", text: "The residence wording could not be parsed reliably, so it does not match any state filter. Confirm the restriction with the employer." }));
      }

      // 9.3 Schedule
      var nightText = /\b(night|nights|overnight|3rd shift|third shift)\b/i.test(shift) ? "Mentioned in the shift details" : "Not stated";
      var scheduleKids = [
        dl([
          ["Shift or hours", jobValue(job.shift_text, "Not stated")],
          ["Work time zone", workTzDisplay],
          ["Shift time zone named", tzInfo.shiftText || "Not stated"],
          ["Shift window (original)", tzInfo.shiftWindow || "Not stated"],
          ["Weekends", weekendText(job)],
          ["Night or overnight shifts", nightText]
        ])
      ];

      // 9.4 Experience
      var expBucket = experienceBucket(job);
      var years = minYearsForJob(job);
      var yearsText = expBucket === "see_requirements"
        ? "See employer requirements"
        : (years === null ? "Not stated" : years + (years === 1 ? " year" : " years") + " (as stated in the posting)");
      var experienceKids = [
        dl([
          ["Minimum experience", jobValue(job.required_experience, "Not stated")],
          ["Experience category", experienceLabel(job)],
          ["Minimum years stated", yearsText],
          ["Preferred qualifications", jobValue(job.preferred_experience, "Not stated")],
          ["Specialty", jobValue(job.specialty, "Not stated")]
        ])
      ];

      // 9.5 Compensation
      var compKids = [
        dl([["Pay", isUnknown(job.salary_text) ? "Not publicly stated by the employer." : text(job.salary_text)]]),
        h("p", { class: "rn-detail-note", text: "Only amounts the employer states are shown. Compact Index does not estimate pay." })
      ];

      // 9.6 Source and verification
      var sourceRows = [
        ["Employer", jobValue(job.employer_name, "Not stated")],
        ["Job ID", jobValue(job.source_job_id, "Not stated")],
        ["Original posting date", isUnknown(job.posted_at) ? "Not stated" : "Posted " + formatDayShort(job.posted_at)],
        ["Last verified", verifiedStamp]
      ];
      if (live) sourceRows.push(["Valid until", formatTimestampUtc(job.valid_until)]);
      var canonLink = sample ? null : linkOrNull(job.canonical_url, "Open the employer's official posting");
      var applyLink = sample ? null : linkOrNull(job.apply_url, "Open the employer application page");
      if (canonLink) sourceRows.push(["Official job posting", canonLink]);
      if (applyLink) sourceRows.push(["Verified application link", applyLink]);
      sourceRows.push(["How this was verified", live
        ? "Checked against the employer's official posting and application link on " + verifiedStamp + ". Removed after 48 hours without re-checking, at any deadline the employer states, or when the employer closes the role."
        : "Research example checked on " + verifiedStamp + ". Re-check the employer's current posting before applying."]);
      sourceRows.push(["Remote work evidence", jobValue(job.remote_evidence_short, sample ? "Not recorded for this research example" : "Not stated")]);
      sourceRows.push(["RN qualification evidence", jobValue(job.rn_evidence_short || job.license_evidence_short, "Not stated")]);
      var sourceKids = [dl(sourceRows)];

      // 9.7 Next steps + employer questions
      var actions = h("div", { class: "rn-actions" });
      if (live && canonLink) {
        actions.appendChild(h("a", { class: "btn btn-teal", href: safeHttpsUrl(job.canonical_url), target: "_blank", rel: "noopener noreferrer nofollow", "data-external": "", text: "View employer posting" }));
      }
      if (live && applyLink && safeHttpsUrl(job.apply_url) !== safeHttpsUrl(job.canonical_url)) {
        actions.appendChild(h("a", { class: "btn btn-outline", href: safeHttpsUrl(job.apply_url), target: "_blank", rel: "noopener noreferrer nofollow", "data-external": "", text: "Open application" }));
      }
      var detailHref = live ? jobDetailPath(job) : "";
      if (detailHref) {
        actions.appendChild(h("a", { class: "btn btn-outline rn-job-link rn-job-detail-link", href: detailHref, text: "View job details" }));
      }
      var textLinks = h("p", { class: "rn-next-links" });
      textLinks.appendChild(h("a", { href: "/compacts/nlc/", text: "Check NLC rules" }));
      textLinks.appendChild(document.createTextNode(" \u00b7 "));
      textLinks.appendChild(h("a", { href: "/tools/checker/?compact=nlc", text: "Open the license checker" }));
      textLinks.appendChild(document.createTextNode(" \u00b7 "));
      textLinks.appendChild(h("a", { href: "/method/#jobs-data", text: "How listings are checked" }));
      var allowed = allowedStatesFor(job, cfg);
      var linkedAllowedCode = null;
      if (allowed.mode === "explicit" && allowed.states.length === 1) {
        var code = allowed.states[0];
        if (stateSlugs[code]) {
          linkedAllowedCode = code;
          textLinks.appendChild(document.createTextNode(" \u00b7 "));
          textLinks.appendChild(h("a", { href: "/states/" + stateSlugs[code] + "/", text: "Read " + (stateNames[code] || code) + " licensing rules" }));
        }
      }
      // Employer license wording that names a state: link that state's official
      // rules, kept explicitly separate from any residence restriction below.
      // When the residence section already linked the same state, reuse that
      // single link instead of repeating the same destination twice. Every
      // state named in the license wording gets a link, not just the first.
      var licenseStates = licenseStatesFor(job);
      var linkedLicenseCodes = [];
      licenseStates.forEach(function (lcode) {
        if (!stateSlugs[lcode]) return;
        if (lcode === linkedAllowedCode) return;
        if (linkedLicenseCodes.indexOf(lcode) !== -1) return;
        linkedLicenseCodes.push(lcode);
        textLinks.appendChild(document.createTextNode(" \u00b7 "));
        textLinks.appendChild(h("a", { href: "/states/" + stateSlugs[lcode] + "/", text: "Read " + (stateNames[lcode] || lcode) + " licensing rules (license wording)" }));
      });
      actions.appendChild(textLinks);
      if (licenseStates.length) {
        var licenseNames = licenseStates.map(function (c) { return stateNames[c] || c; });
        var licenseNamesText = licenseNames.length > 1
          ? licenseNames.slice(0, -1).join(", ") + " and " + licenseNames[licenseNames.length - 1]
          : licenseNames[0];
        actions.appendChild(h("p", { class: "rn-detail-note", text: "Employer license wording names " + licenseNamesText + ". That license requirement is separate from any residence restriction: a role can name one state's license while limiting where you live, or the reverse. Confirm both with the employer and the relevant state board." }));
      }
      if (sample) {
        actions.appendChild(h("p", { class: "rn-detail-note", text: "Research example \u2014 these roles may have closed. Re-check the employer's current posting before applying." }));
      }
      actions.appendChild(h("p", { class: "rn-detail-note", text: "Compact Index does not apply on your behalf, collect r\u00e9sum\u00e9s or license numbers, or require an account. Confirm requirements with the employer and the relevant state board." }));

      var qWrap = h("div", { class: "rn-questions-wrap" });
      var qs = questionsFor(job);
      qWrap.appendChild(h("h5", { class: "rn-subhead", text: "Questions to ask the employer" }));
      if (!qs.length) {
        qWrap.appendChild(h("p", { class: "rn-detail-note", text: "The posting states these requirements clearly. Confirm the details with the employer before applying." }));
      } else {
        qWrap.appendChild(h("p", { class: "rn-detail-note", text: "Copy any question the posting leaves unanswered. Nothing is sent automatically." }));
        var ul = h("ul", { class: "rn-questions" });
        qs.forEach(function (q) {
          var btn = h("button", { type: "button", class: "rn-copy", "data-copy-question": "", text: "Copy question" });
          ul.appendChild(h("li", { class: "rn-question" }, [
            h("p", { class: "rn-question-text", text: q.text }),
            btn
          ]));
        });
        qWrap.appendChild(ul);
        qWrap.appendChild(h("p", { class: "rn-copy-status", "data-copy-status": "", role: "status", "aria-live": "polite" }));
        var fb = h("textarea", { class: "rn-copy-fallback", "data-copy-fallback": "", readonly: "", rows: "2", "aria-label": "Question text to copy manually" });
        fb.hidden = true;
        qWrap.appendChild(fb);
      }

      var grid = h("div", { class: "rn-detail-grid" }, [
        section("License requirements", licenseKids),
        section("Location and residency", locationKids),
        section("Schedule", scheduleKids),
        section("Experience", experienceKids),
        section("Compensation", compKids),
        section("Source and verification", sourceKids)
      ]);
      detail.appendChild(grid);
      detail.appendChild(section("Next steps", [actions, qWrap]));
      return detail;
    }

    function buildCard(job, domId) {
      var sample = !live;
      var ruleKey = licenseBucket(job);
      var tag = sample
        ? h("span", { class: "job-tag is-sample", text: "Research example \u00b7 checked " + formatTimestampUtc(job.last_verified_at) })
        : h("span", { class: "job-tag is-live", text: "Verified " + formatTimestampUtc(job.last_verified_at) });
      var tags = h("p", { class: "rn-job-tags" }, [tag]);
      if (compactPreferred(job)) tags.appendChild(h("span", { class: "job-flag", text: "Compact preferred" }));

      var specified = jobValue(job.specified_licenses, "");
      var fields = cardFields(job);
      var licenseDd = h("dd");
      licenseDd.appendChild(h("strong", { text: fields.license }));
      if (fields.preferredNote) licenseDd.appendChild(h("span", { class: "rn-key-sub rn-preferred-note", text: fields.preferredNote }));
      if (specified) licenseDd.appendChild(h("span", { class: "rn-key-sub", text: specified }));

      var resDd = h("dd");
      if (fields.residencyStrong) {
        resDd.appendChild(h("strong", { class: "rn-res-strong", text: fields.residency }));
      } else {
        resDd.textContent = fields.residency;
      }
      if (fields.residencyZones) {
        resDd.appendChild(h("span", { class: "rn-key-sub", text: fields.residencyZones }));
      }
      var key = h("dl", { class: "rn-job-key" }, [
        h("div", { class: "rn-key" }, [h("dt", { text: "License" }), licenseDd]),
        h("div", { class: "rn-key" }, [h("dt", { text: "Residency" }), resDd]),
        h("div", { class: "rn-key" }, [h("dt", { text: "Schedule" }), h("dd", { text: fields.schedule })]),
        h("div", { class: "rn-key" }, [h("dt", { text: "Experience" }), h("dd", { text: fields.experience })])
      ]);

      var postedText = sample ? "" : (isUnknown(job.posted_at) ? "Posted date not stated" : "Posted " + formatDayShort(job.posted_at));
      // Sample builds have no live detail Pages Function route: never render a
      // detail link that would 404.
      var detailPath = live ? jobDetailPath(job) : "";
      var btn = h("button", { type: "button", class: "rn-job-toggle", "data-job-toggle": "", "aria-expanded": "false", "aria-controls": domId, text: "View details" });
      var inCompare = compareIds.indexOf(domId) !== -1;
      var compareBtn = h("button", {
        type: "button",
        class: "rn-job-compare",
        "data-job-compare": domId,
        "aria-pressed": inCompare ? "true" : "false",
        text: inCompare ? "In compare" : "Compare"
      });
      var footActions = [btn, compareBtn];
      var foot = h("div", { class: "rn-job-foot" }, [
        h("span", { class: "rn-job-posted", text: postedText }),
        h("div", { class: "rn-job-foot-actions" }, footActions)
      ]);

      var titleNode = detailPath
        ? h("a", { class: "rn-job-title-link", href: detailPath, text: text(job.title) })
        : text(job.title);
      var card = h("article", { class: "rn-job", "data-job-id": text(job.source_job_id), "data-compact-rule": ruleKey, "data-compact-preferred": compactPreferred(job) ? "true" : "false" }, [
        h("div", { class: "rn-job-head" }, [
          h("div", { class: "rn-job-heading" }, [
            h("h3", { class: "rn-job-title" }, [titleNode]),
            h("p", { class: "rn-job-employer" }, [text(job.employer_name) + " ", h("span", { class: "rn-job-id", text: "Job ID " + text(job.source_job_id) })])
          ]),
          tags
        ]),
        key,
        foot
      ]);

      var detail = buildDetail(job, domId);
      if (expanded[domId]) {
        detail.hidden = false;
        btn.setAttribute("aria-expanded", "true");
        btn.textContent = "Hide details";
      } else {
        detail.hidden = true;
      }
      card.appendChild(detail);
      return card;
    }

    function renderList(sorted) {
      if (!els.list) return;
      ssrCardsPresent = false;
      browser.classList.remove("is-live-loading");
      els.list.textContent = "";
      sorted.forEach(function (job) {
        els.list.appendChild(buildCard(job, domIdFor(job)));
      });
    }

    // ---- expiry -----------------------------------------------------------
    function scheduleExpiry(valid) {
      clearExpiry();
      if (!live || !valid || !valid.length) return;
      var now = nowMs();
      var nearest = core.nearestExpiry(valid, now, ttlMs);
      if (nearest === Infinity) return;
      var delay = Math.max(250, Math.min(nearest - now + 50, 2147483000));
      expiryTimer = setTimeout(function () { renderAll(); }, delay);
    }

    // ---- main render ------------------------------------------------------
    function validJobs() {
      if (!live) return roleLock ? filterByRoleLock(jobs, roleLock) : jobs.slice();
      // Same strict public-job rule as the homepage and checker
      // (jobs-validity.js): https source links, real identity fields,
      // non-future verification, plus the shared expiry/TTL bounds.
      var valid = typeof core.validPublicJobs === "function"
        ? core.validPublicJobs(jobs, nowMs(), ttlMs)
        : core.validJobs(jobs, nowMs(), ttlMs);
      return roleLock ? filterByRoleLock(valid, roleLock) : valid;
    }

    function renderAll() {
      if (live && !dataReady) { syncControls(); return; }
      if (live) setFiltersBusy(false);
      var valid = validJobs();
      if (!valid.length) {
        clearExpiry();
        ssrCardsPresent = false;
        renderCount(null);
        hideActive();
        if (els.list) els.list.textContent = "";
        setSupplyVisible(false);
        updateSummary([]);
        compareIds = [];
        comparePanelOpen = false;
        setCompareNotice("");
        renderCompare();
        if (live) {
          showState("empty", "No recently verified openings.",
            "Every listing must pass a fresh check against the employer's official posting and is removed when it expires or closes. Check the NLC rules or use the license checker in the meantime.",
            [{ label: "Check NLC rules", href: "/compacts/nlc/" }, { label: "Open the license checker", href: "/tools/checker/?compact=nlc" }]);
        } else {
          showState("empty", "No research examples are available right now.",
            "Dated research examples will appear here when available. Check the NLC rules or use the license checker in the meantime.",
            [{ label: "Check NLC rules", href: "/compacts/nlc/" }, { label: "Open the license checker", href: "/tools/checker/?compact=nlc" }]);
        }
        return;
      }
      var cleanedCompare = cleanCompareIds(compareIds, valid);
      if (cleanedCompare.length !== compareIds.length) {
        compareIds = cleanedCompare;
        if (compareIds.length < 2) comparePanelOpen = false;
        saveView();
      }
      if (compareIds.length < 2) comparePanelOpen = false;
      setSupplyVisible(true);
      options = buildFilterOptions(valid);
      var sig = optionsSig(options);
      if (!controlsBuilt || sig !== controlsSig) {
        buildControls();
        buildQuickFilters(valid);
      }
      syncControls();
      syncQuickFilters();
      var filtered = filterJobs(valid, filterState, cfg);
      var sorted = sortJobs(filtered, filterState.sort);
      renderCount(sorted.length, valid.length);
      renderActive();
      updateSummary(valid);
      if (sorted.length) {
        hideState();
        renderList(sorted);
        scheduleExpiry(valid);
      } else {
        // Even with zero matching filters, valid jobs still expire: keep the
        // expiry timer alive so the count/summary update when they do.
        scheduleExpiry(valid);
        ssrCardsPresent = false;
        if (els.list) els.list.textContent = "";
        var tzHint = stateZeroTimezoneHint(valid, filterState, cfg);
        if (tzHint) {
          var stateName = stateNames[tzHint.stateCode] || tzHint.stateCode;
          var tzBody = "No openings explicitly list " + stateName + " by state name. However, " + tzHint.tzCount +
            " opening" + (tzHint.tzCount === 1 ? "" : "s") +
            " matching your other filters are restricted by time zone (confirm eligibility with the employer).";
          showState("no-results", "No openings match these filters.", tzBody, [
            { label: "Show time-zone-restricted openings", action: "tz-openings" },
            { label: "Clear filters", action: "clear" }
          ]);
        } else {
          showState("no-results", "No openings match these filters.",
            "Try removing a filter or clearing all filters to see every verified opening.",
            [{ label: "Clear filters", action: "clear" }]);
        }
      }
      syncCompareButtons();
      renderCompare();
    }

    // ---- fetch (live) -----------------------------------------------------
    function failState(kind) {
      clearExpiry();
      ssrCardsPresent = false;
      setFiltersBusy(false);
      if (els.list) els.list.textContent = "";
      renderCount(null);
      hideActive();
      setSupplyVisible(false);
      if (els.summary && els.summary.getAttribute("data-static") !== "1") els.summary.textContent = "Verified openings could not be loaded.";
      if (kind === "not_found") {
        showState("unavailable", "Live job listings are not available in this build.",
          "No cached postings are shown. You can still check the NLC rules or open the license checker.",
          [{ label: "Check NLC rules", href: "/compacts/nlc/" }, { label: "Open the license checker", href: "/tools/checker/?compact=nlc" }]);
      } else if (kind === "timeout") {
        showState("timeout", "The listings feed did not respond in time.",
          "We could not confirm current openings within " + Math.round(timeoutMs / 1000) + " seconds. No cached or expired postings are shown.",
          [{ label: "Try again", action: "retry" }]);
      } else if (kind === "invalid") {
        showState("unavailable", "The listings feed returned unexpected data.",
          "No postings are shown until the feed can be confirmed. Try again in a moment.",
          [{ label: "Try again", action: "retry" }]);
      } else if (kind === "degraded") {
        showState("unavailable", "Job listings are temporarily degraded.",
          "The most recent verification run had problems, so no listings can be confirmed right now. No cached or expired postings are shown.",
          [{ label: "Try again", action: "retry" }]);
      } else if (kind === "http") {
        showState("unavailable", "We couldn't refresh these listings.",
          "The listings feed returned an error, so no cached or expired postings are shown. Try again in a moment.",
          [{ label: "Try again", action: "retry" }]);
      } else {
        showState("unavailable", "We couldn't reach the listings feed.",
          "Check your connection and try again. No cached or expired postings are shown.",
          [{ label: "Try again", action: "retry" }]);
      }
    }

    function fetchJobs(force) {
      if (!live || !core) return;
      var now = nowMs();
      if (!force && now - lastFetchAt < 8000) { if (dataReady) renderAll(); return; }
      if (inflight) return;
      inflight = true;
      lastFetchAt = now;
      var mySeq = ++requestSeq;
      if (!dataReady) setFiltersBusy(true);
      if (!dataReady && !ssrCardsPresent) {
        setSupplyVisible(false);
        showState("loading", "Checking current listings\u2026", "Each role is shown only after a current validity check.");
      }
      var controller = null;
      if (typeof AbortController === "function") {
        try { controller = new AbortController(); } catch (e) { controller = null; }
      }
      inflightController = controller;
      var opts = { timeoutMs: timeoutMs };
      if (controller && controller.signal) opts.signal = controller.signal;
      core.fetchPayload(browser.getAttribute("data-jobs-api") || "/api/jobs/remote-rn", typeof fetch === "function" ? fetch : null, opts)
        .then(function (payload) {
          if (mySeq !== requestSeq) return;
          if (!payload || typeof payload !== "object" || !Array.isArray(payload.jobs)) {
            dataReady = false;
            jobs = [];
            lastPayload = null;
            failState("invalid");
            return;
          }
          var verdict = typeof core.evaluatePayload === "function"
            ? core.evaluatePayload(payload, nowMs(), ttlMs)
            : { usable: true, reason: payload.status === "empty" ? "empty" : "ok" };
          if (verdict.reason === "degraded" || verdict.reason === "unavailable") {
            // jobs-validity returns usable:true / reason "ok" for a degraded
            // payload that still carries valid public jobs; only an empty or
            // unavailable feed lands here and fails closed.
            lastPayload = null;
            dataReady = false;
            jobs = [];
            failState("degraded");
            return;
          }
          if (["ok", "empty", "no_valid_jobs"].indexOf(verdict.reason) === -1) {
            lastPayload = null;
            dataReady = false;
            jobs = [];
            failState("invalid");
            return;
          }
          lastPayload = payload;
          jobs = verdict.usable ? payload.jobs.slice() : [];
          dataReady = true;
          if (!restoredView) {
            restoredView = true;
            var restored = storedViewNow();
            applyStoredExpanded(restored);
            applyStoredQ(restored);
            applyStoredCompare(restored);
            renderAll();
            if (restored) { try { if (typeof root.scrollTo === "function") root.scrollTo(0, restored.scrollY); } catch (e) { /* ignore */ } }
          } else {
            renderAll();
          }
        })
        .catch(function (err) {
          if (mySeq !== requestSeq) return;
          dataReady = false;
          jobs = [];
          lastPayload = null;
          failState(err && err.kind ? err.kind : "network");
        })
        .then(function () {
          if (inflightController === controller) inflightController = null;
          if (mySeq === requestSeq) inflight = false;
        });
    }

    // ---- history / scroll -------------------------------------------------
    function saveView() {
      try {
        var valid = validJobs();
        var openIds = [];
        var allowed = {};
        valid.forEach(function (j) { allowed[domIdFor(j)] = true; });
        Object.keys(expanded).forEach(function (id) {
          if (expanded[id] && allowed[id]) openIds.push(id);
        });
        var viewPath = root.location ? root.location.pathname : "";
        var value = buildStoredView(root.location.search, root.scrollY || 0, Date.now(), openIds, filterState.q, cleanCompareIds(compareIds, valid), viewPath);
        storeView(sessionStorage, value, viewPath);
      } catch (e) { /* storage unavailable */ }
    }

    function storedViewNow() {
      try {
        return loadStoredView(sessionStorage, root.location.search, Date.now(), root.location ? root.location.pathname : "");
      } catch (e) { return null; }
    }

    function applyStoredQ(v) {
      if (!v || typeof v.q !== "string" || !v.q) return;
      if (filterState.q) return; // legacy URL q or live typing wins over storage
      filterState.q = cleanStoredQ(v.q);
      if (els.search) els.search.value = filterState.q;
    }

    function applyStoredExpanded(v) {
      expanded = {};
      if (!v || !Array.isArray(v.expanded) || !v.expanded.length) return;
      // Only currently valid jobs can be re-expanded, so an expired role can
      // never be restored from storage or browser history.
      var ids = cleanExpandedIds(v.expanded, validJobs());
      ids.forEach(function (id) { expanded[id] = true; });
    }

    function restoreView() {
      var v = storedViewNow();
      if (!v) return;
      applyStoredExpanded(v);
      applyStoredCompare(v);
      if (live && dataReady) renderAll();
      try { if (typeof root.scrollTo === "function") root.scrollTo(0, v.scrollY); } catch (e) { /* ignore */ }
    }

    function applyAndSync(push) {
      var url = root.location.pathname + toQuery(filterState);
      var current = (root.location.pathname || "/") + (root.location.search || "");
      var changed = url !== current;
      // Never touch browser history when the URL is already canonical: typing
      // free-text search (?q is never serialized) used to call replaceState on
      // every keystroke.
      try {
        if (changed && push && root.history && root.history.pushState) {
          var prev = root.history.state && typeof root.history.state === "object" ? root.history.state : {};
          root.history.replaceState(extend(prev, { rnScroll: root.scrollY || 0 }), "");
          root.history.pushState({ rnScroll: root.scrollY || 0 }, "", url);
        } else if (changed && root.history && root.history.replaceState) {
          var cur = root.history.state && typeof root.history.state === "object" ? root.history.state : {};
          root.history.replaceState(extend(cur, { rnScroll: root.scrollY || 0 }), "", url);
        }
      } catch (e) { /* file:// or sandboxed history */ }
      saveView();
      renderAll();
    }

    function clearFilters(push) {
      var sort = filterState.sort;
      filterState = defaultState();
      filterState.sort = sort;
      if (searchTimer) { clearTimeout(searchTimer); searchTimer = null; }
      if (els.search) els.search.value = "";
      // Clearing the search must also clear the stored copy in sessionStorage.
      try { saveView(); } catch (e) { /* storage unavailable */ }
      if (els.fields) {
        var more = els.fields.querySelector("[data-jobs-more]");
        // keep the "more filters" disclosure state as-is
        void more;
      }
      applyAndSync(push);
    }

    // ---- panel (mobile) ---------------------------------------------------
    function setPanel(open, focusToggle) {
      panelOpen = !!open;
      if (els.form) {
        if (panelOpen) els.form.classList.add("is-open");
        else els.form.classList.remove("is-open");
      }
      if (els.toggle) els.toggle.setAttribute("aria-expanded", panelOpen ? "true" : "false");
      if (panelOpen && els.form && root.innerWidth <= 900 && root.scrollTo) {
        // On small screens the inline panel opens below the toolbar; bring its
        // top into view instantly (below the sticky header) so the controls and
        // sticky actions are usable without waiting for a smooth scroll.
        try {
          var top = els.form.getBoundingClientRect().top + (root.pageYOffset || 0) - 84;
          top = Math.max(0, top);
          try {
            root.scrollTo({ top: top, left: 0, behavior: "instant" });
          } catch (e2) {
            root.scrollTo(0, top);
          }
        } catch (e) { /* ignore */ }
      }
      if (focusToggle && els.toggle && els.toggle.focus) els.toggle.focus();
    }

    // ---- copy question ----------------------------------------------------
    function feedback(ok, btn, statusEl, fallbackEl) {
      if (ok) {
        fallbackEl.hidden = true;
        statusEl.textContent = "Copied question to clipboard.";
        btn.textContent = "Copied";
        if (btn._rnTimer) clearTimeout(btn._rnTimer);
        btn._rnTimer = setTimeout(function () { btn.textContent = "Copy question"; }, 2000);
      } else {
        fallbackEl.hidden = false;
        try { fallbackEl.focus(); fallbackEl.select(); } catch (e) { /* ignore */ }
        statusEl.textContent = "Clipboard access is unavailable. The question is selected below \u2014 press Ctrl+C or Command+C to copy.";
      }
    }

    function copyQuestion(textValue, btn, statusEl, fallbackEl) {
      var legacy = function () {
        var ok = false;
        try {
          fallbackEl.hidden = false;
          fallbackEl.value = textValue;
          fallbackEl.focus();
          fallbackEl.select();
          ok = !!(document.execCommand && document.execCommand("copy"));
        } catch (e) { ok = false; }
        feedback(ok, btn, statusEl, fallbackEl);
      };
      if (root.navigator && root.navigator.clipboard && typeof root.navigator.clipboard.writeText === "function") {
        try {
          root.navigator.clipboard.writeText(textValue).then(function () { feedback(true, btn, statusEl, fallbackEl); }, legacy);
          return;
        } catch (e) { /* fall through */ }
      }
      legacy();
    }

    function closestAttr(node, attr) {
      var n = node;
      while (n && n.getAttribute) {
        if (n.getAttribute(attr) !== null) return n;
        n = n.parentNode;
      }
      return null;
    }

    // ---- events -----------------------------------------------------------
    function onFilterChange(ev) {
      var t = ev.target;
      if (!t || !t.getAttribute) return;
      var group = t.getAttribute("data-filter");
      if (group && filterState[group]) {
        var v = t.value;
        var arr = filterState[group];
        if (t.checked) { if (arr.indexOf(v) === -1) arr.push(v); }
        else { filterState[group] = arr.filter(function (x) { return x !== v; }); }
        applyAndSync(true);
        return;
      }
      if (t.getAttribute("data-filter-state") !== null) {
        filterState.state = t.value || "";
        applyAndSync(true);
      }
    }

    if (els.form) {
      els.form.addEventListener("submit", function (ev) { ev.preventDefault(); });
      els.form.addEventListener("change", onFilterChange);
    }
    if (els.quick) {
      els.quick.addEventListener("click", function (ev) {
        var qb = closestAttr(ev.target, "data-quick-filter");
        if (!qb) return;
        toggleQuick(qb.getAttribute("data-quick-group"), qb.getAttribute("data-quick-value"));
      });
      els.quick.addEventListener("change", function (ev) {
        var qt = ev.target;
        if (qt && qt.getAttribute && qt.getAttribute("data-quick-state") !== null) {
          filterState.state = qt.value || "";
          applyAndSync(true);
        }
      });
    }
    if (els.compareBar) {
      els.compareBar.addEventListener("click", function (ev) {
        var rm = closestAttr(ev.target, "data-compare-remove");
        if (rm) { removeCompare(rm.getAttribute("data-compare-remove")); return; }
        if (closestAttr(ev.target, "data-compare-clear")) { clearCompare(); return; }
        if (closestAttr(ev.target, "data-compare-open")) {
          var wasOpen = comparePanelOpen;
          var justOpened = false;
          if (compareIds.length >= 2) {
            comparePanelOpen = !comparePanelOpen;
            setCompareNotice("");
            justOpened = comparePanelOpen;
          } else {
            setCompareNotice("Select one more role to compare side by side.");
          }
          renderCompare();
          if (justOpened) {
            scrollComparePanelIntoView();
            focusCompareHeading();
          } else if (wasOpen && !comparePanelOpen) {
            focusCompareOpener();
          }
        }
      });
    }
    if (els.comparePanel) {
      els.comparePanel.addEventListener("click", function (ev) {
        var prm = closestAttr(ev.target, "data-compare-remove");
        if (prm) removeCompare(prm.getAttribute("data-compare-remove"));
      });
    }
    if (els.search) {
      els.search.addEventListener("input", function () {
        filterState.q = els.search.value.slice(0, 80);
        if (searchTimer) clearTimeout(searchTimer);
        searchTimer = setTimeout(function () {
          searchTimer = null;
          applyAndSync(false);
        }, 150);
      });
    }
    if (els.sort) {
      els.sort.addEventListener("change", function () {
        filterState.sort = els.sort.value === "posted" ? "posted" : "verified";
        applyAndSync(true);
      });
    }
    if (els.clearAll) els.clearAll.addEventListener("click", function () { clearFilters(true); });
    if (els.done) els.done.addEventListener("click", function () { setPanel(false, true); });
    if (els.toggle) {
      els.toggle.addEventListener("click", function () {
        if (live && !dataReady) return;
        setPanel(!panelOpen, false);
      });
    }
    if (els.active) {
      els.active.addEventListener("click", function (ev) {
        var rm = closestAttr(ev.target, "data-remove-filter");
        if (rm) {
          var chips = els.active.querySelectorAll("[data-remove-filter]");
          var idx = -1;
          for (var ci = 0; ci < chips.length; ci++) {
            if (chips[ci] === rm) { idx = ci; break; }
          }
          var g = rm.getAttribute("data-group");
          var v = rm.getAttribute("data-value");
          if (g === "q") filterState.q = "";
          else if (g === "state") filterState.state = "";
          else if (filterState[g]) filterState[g] = filterState[g].filter(function (x) { return x !== v; });
          applyAndSync(true);
          var nextChips = els.active ? els.active.querySelectorAll("[data-remove-filter]") : [];
          if (nextChips.length) {
            nextChips[Math.min(Math.max(idx, 0), nextChips.length - 1)].focus();
          } else if (els.clearAll && !els.clearAll.hidden && els.clearAll.focus) {
            els.clearAll.focus();
          } else if (els.toggle && els.toggle.focus) {
            els.toggle.focus();
          }
          return;
        }
        if (closestAttr(ev.target, "data-clear-all-inline")) {
          clearFilters(true);
          if (els.toggle && els.toggle.focus) els.toggle.focus();
          else if (els.search && els.search.focus) els.search.focus();
        }
      });
    }
    if (els.state) {
      els.state.addEventListener("click", function (ev) {
        if (closestAttr(ev.target, "data-jobs-retry")) {
          fetchJobs(true);
          return;
        }
        if (closestAttr(ev.target, "data-jobs-show-tz-openings")) {
          filterState = timezoneRestrictedState(filterState);
          applyAndSync(true);
          return;
        }
        if (closestAttr(ev.target, "data-jobs-clear-filters")) clearFilters(true);
      });
    }
    if (els.list) {
      els.list.addEventListener("click", function (ev) {
        var cmpBtn = closestAttr(ev.target, "data-job-compare");
        if (cmpBtn) {
          var compareId = cmpBtn.getAttribute("data-job-compare");
          if (compareId) {
            var cmpRes = toggleCompareId(compareIds, compareId, validJobs());
            compareIds = cmpRes.compare;
            if (compareIds.length < 2) comparePanelOpen = false;
            setCompareNotice(cmpRes.notice);
            syncCompareButtons();
            saveView();
            renderCompare();
          }
          return;
        }
        var toggle = closestAttr(ev.target, "data-job-toggle");
        if (toggle) {
          var card = closestAttr(toggle, "data-job-id");
          var detail = card ? card.querySelector("[data-job-detail]") : null;
          if (!detail) return;
          var id = detail.id;
          var open = !expanded[id];
          expanded[id] = open;
          detail.hidden = !open;
          toggle.setAttribute("aria-expanded", open ? "true" : "false");
          toggle.textContent = open ? "Hide details" : "View details";
          saveView();
          return;
        }
        var copyBtn = closestAttr(ev.target, "data-copy-question");
        if (copyBtn) {
          var det = closestAttr(copyBtn, "data-job-detail");
          if (!det) return;
          var q = copyBtn.parentNode ? copyBtn.parentNode.querySelector(".rn-question-text") : null;
          var statusEl = det.querySelector("[data-copy-status]");
          var fallbackEl = det.querySelector("[data-copy-fallback]");
          if (q && statusEl && fallbackEl) copyQuestion(q.textContent || "", copyBtn, statusEl, fallbackEl);
        }
      });
      els.list.addEventListener("click", function (ev) {
        if (closestAttr(ev.target, "data-external")) saveView();
      }, true);
    }

    document.addEventListener("keydown", function (ev) {
      if (ev.key !== "Escape" && ev.key !== "Esc") return;
      if (comparePanelOpen) {
        comparePanelOpen = false;
        setCompareNotice("");
        renderCompare();
        focusCompareOpener();
        return;
      }
      if (panelOpen) {
        setPanel(false, true);
      }
    });

    root.addEventListener("popstate", function (ev) {
      var prevQ = filterState.q;
      filterState = parseQuery(root.location.search);
      if (!filterState.q) filterState.q = prevQ;
      if (roleLock) filterState.role = [];
      if (hasQParam(root.location.search)) {
        try {
          if (root.history && root.history.replaceState) {
            root.history.replaceState(root.history.state || null, "", (root.location.pathname || "/") + stripQParam(root.location.search) + ((root.location && root.location.hash) ? root.location.hash : ""));
          }
        } catch (e) { /* ignore */ }
      }
      syncControls();
      renderAll();
      var y = ev && ev.state && typeof ev.state.rnScroll === "number" ? ev.state.rnScroll : null;
      if (y !== null && root.scrollTo) root.scrollTo(0, y);
    });

    // Invalidate any in-flight request so a late response from before a
    // foreground restore / reset can never overwrite the fresh state.
    function invalidateInflight() {
      requestSeq++;
      inflight = false;
      if (inflightController) {
        try { inflightController.abort(); } catch (e) { /* ignore */ }
        inflightController = null;
      }
      clearExpiry();
    }

    function revalidateOnReturn(force) {
      if (!live) return;
      if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
      var now = Date.now();
      // visibilitychange + focus fire back-to-back when a tab regains focus;
      // collapse them into a single re-render/refresh. Invalidation must run
      // only after this dedupe gate: otherwise focus starts a fresh request
      // and the following visibilitychange aborts it, then gets deduped away,
      // leaving no request in flight at all.
      if (now - lastRevalidateAt < 1000) return;
      lastRevalidateAt = now;
      invalidateInflight();
      if (dataReady) renderAll();
      fetchJobs(force === true);
    }

    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState === "visible") {
        revalidateOnReturn(true);
      }
    });
    root.addEventListener("pageshow", function (ev) {
      if (ev && ev.persisted) {
        revalidateOnReturn(true);
        restoreView();
      }
    });
    root.addEventListener("focus", function () { revalidateOnReturn(false); });
    root.addEventListener("online", function () { fetchJobs(true); });
    root.addEventListener("pagehide", function () {
      clearExpiry();
      saveView();
    });

    // ---- start ------------------------------------------------------------
    if (live) {
      if (!core) {
        failState("invalid");
        return;
      }
      ttlMs = core.ttlMsFrom(browser.getAttribute("data-jobs-ttl-hours") || (cfg && cfg.ttlHours));
      var rm = Number(browser.getAttribute("data-jobs-refresh-minutes"));
      refreshMs = (isFinite(rm) && rm > 0 ? rm : 5) * 60 * 1000;
      timeoutMs = core.timeoutFrom(browser.getAttribute("data-jobs-timeout-ms") || (cfg && cfg.timeoutMs));
      setFiltersBusy(true);
      fetchJobs(true);
      refreshTimer = setInterval(function () { fetchJobs(true); }, refreshMs);
      if (refreshTimer && refreshTimer.unref) refreshTimer.unref();
    } else {
      try {
        var dataEl = document.querySelector("[data-jobs-data]");
        jobs = JSON.parse(dataEl ? dataEl.textContent : "[]");
        if (!Array.isArray(jobs)) jobs = [];
      } catch (e) { jobs = []; }
      var restoredSample = storedViewNow();
      applyStoredExpanded(restoredSample);
      applyStoredQ(restoredSample);
      applyStoredCompare(restoredSample);
      renderAll();
      if (els.sort) els.sort.value = filterState.sort;
      if (restoredSample) { try { if (typeof root.scrollTo === "function") root.scrollTo(0, restoredSample.scrollY); } catch (e) { /* ignore */ } }
    }
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})(typeof window !== "undefined" ? window : this);
