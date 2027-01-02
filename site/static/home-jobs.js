/* CompactIndex homepage live RN jobs block (M1.3 / P0-01).
 *
 * - The static HTML never contains live job titles, counts or apply links.
 * - Jobs are fetched from the same-origin M5.1.1 public API and re-validated
 *   against the browser clock with the shared jobs-validity core (same rules
 *   as /jobs/remote-rn/).
 * - Expired or closed roles disappear on the next refresh, at their exact
 *   expiry instant, on focus / visibility / pageshow(bfcache) / online.
 * - Any error hides every listing and keeps the license checker working.
 * - No browser storage caching; if this script or the core fails to load, the
 *   static fallback text remains and no jobs are shown.
 */
(function () {
  "use strict";

  var rootEl = document.querySelector ? document.querySelector("[data-jobs-live]") : null;
  if (!rootEl) return;

  var statusEl = rootEl.querySelector("[data-jobs-live-status]");
  var listEl = rootEl.querySelector("[data-jobs-live-list]");
  var core = window.CompactJobsValidity;
  var api = rootEl.getAttribute("data-jobs-api") || "/api/jobs/remote-rn";

  function clearExpiry() {
    if (expiryTimer) { clearTimeout(expiryTimer); expiryTimer = null; }
  }

  function setStatus(kind, title, body) {
    if (!statusEl) return;
    statusEl.hidden = false;
    statusEl.setAttribute("data-state", kind);
    statusEl.className = "jobs-notice jobs-live-status" + (kind === "unavailable" || kind === "timeout" ? " is-error" : "");
    statusEl.textContent = "";
    var p = document.createElement("p");
    var strong = document.createElement("strong");
    strong.textContent = title;
    p.appendChild(strong);
    if (body) {
      var span = document.createElement("span");
      span.textContent = " " + body;
      p.appendChild(span);
    }
    statusEl.appendChild(p);
  }

  function hideStatus() {
    if (!statusEl) return;
    statusEl.hidden = true;
    statusEl.setAttribute("data-state", "ok");
    statusEl.textContent = "";
  }

  // Fail safe: without the shared validity rules nothing can be confirmed valid.
  if (!core) {
    if (listEl) listEl.textContent = "";
    setStatus("unavailable", "Verified job summaries are temporarily unavailable.", "The license checker above is unaffected.");
    return;
  }

  var ttlMs = core.ttlMsFrom(rootEl.getAttribute("data-jobs-ttl-hours"));
  var refreshMs = (function () {
    var m = Number(rootEl.getAttribute("data-jobs-refresh-minutes"));
    return (isFinite(m) && m > 0 ? m : 5) * 60 * 1000;
  })();
  var timeoutMs = core.timeoutFrom(rootEl.getAttribute("data-jobs-timeout-ms"));
  var maxItems = (function () {
    var n = Number(rootEl.getAttribute("data-jobs-max-items"));
    if (!isFinite(n) || n < 1) n = 3;
    return Math.min(5, Math.floor(n));
  })();

  var expiryTimer = null;
  var refreshTimer = null;
  var lastFetchAt = 0;
  var inflight = false;
  var requestSeq = 0;
  var lastPayload = null;

  var COMPACT_RULE_LABELS = {
    required: "Compact license required",
    accepted: "Compact license accepted",
    not_accepted: "Compact license not accepted",
    unclear: "Compact status not stated — confirm with employer",
    conflict: "License wording conflicts \u2014 verify with employer"
  };
  // Identical three-state "unclear" wording as remote-rn.js, edge_render.js
  // and site/build.py so the same posting reads the same everywhere.
  function mentionsCompact(job) {
    var parts = [job.license_evidence_short, job.compact_evidence_short, job.specified_licenses];
    for (var i = 0; i < parts.length; i++) {
      if (typeof parts[i] === "string" && /\b(?:compact|multi-?state)\b/i.test(parts[i])) return true;
    }
    return false;
  }
  function compactRuleLabel(job, rule) {
    if (rule !== "unclear") return COMPACT_RULE_LABELS[rule] || "Compact status not stated — confirm with employer";
    if (job.compact_preferred) return "Compact preferred — confirm license requirement with employer";
    if (mentionsCompact(job)) return "Compact mentioned — wording unclear, confirm with employer";
    return COMPACT_RULE_LABELS.unclear;
  }
  var RESIDENCE_LABELS = {
    required_in_state: "Residence in a specific state required",
    restricted_states: "Restricted to listed states",
    restricted_to_posting_locations: "Restricted to posting locations",
    restricted_time_zones: "Restricted by time zone"
  };
  var MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

  function nowMs() { return Date.now(); }

  // Deterministic job slug: identical algorithm in edge_render.js and
  // site/static/jobs/remote-rn.js.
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

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = String(text);
    return n;
  }

  function jobValue(value, fallback) {
    if (fallback === undefined) fallback = "Not stated";
    var text = value === null || value === undefined ? "" : String(value).trim();
    if (!text || ["not stated", "not_stated", "unknown", "n/a"].indexOf(text.toLowerCase()) !== -1) return fallback;
    return text;
  }

  // Residence summary ported 1:1 from site/static/jobs/remote-rn.js so the
  // homepage preview, list cards and edge SSR show identical wording.
  function residenceKey(job) {
    var rule = String((job && job.residence_rule) || "not_stated").trim() || "not_stated";
    return RESIDENCE_LABELS[rule] ? rule : "not_stated";
  }

  function residenceStructured(job) {
    var scope = job && job.residence_scope !== null && job.residence_scope !== undefined ? String(job.residence_scope).trim() : "";
    var status = job && job.residence_parse_status !== null && job.residence_parse_status !== undefined ? String(job.residence_parse_status).trim() : "";
    var allowedSrc = job && Array.isArray(job.residence_allowed_codes) ? job.residence_allowed_codes
      : (job && Array.isArray(job.allowed_residence_state_codes) ? job.allowed_residence_state_codes : null);
    var excludedSrc = job && Array.isArray(job.residence_excluded_codes) ? job.residence_excluded_codes
      : (job && Array.isArray(job.excluded_residence_state_codes) ? job.excluded_residence_state_codes : null);
    var allowed = Array.isArray(allowedSrc) ? allowedSrc.slice() : [];
    var excluded = Array.isArray(excludedSrc) ? excludedSrc.slice() : [];
    var restrictions = job && job.residence_restrictions_text ? String(job.residence_restrictions_text).trim() : "";
    var evidence = (job && job.residence_evidence ? String(job.residence_evidence).trim() : "")
      || (job && job.allowed_residence_states ? String(job.allowed_residence_states).trim() : "");
    if (!status && !scope) {
      return { scope: "unknown", status: "ambiguous", allowed: [], excluded: [], restrictions: "", evidence: evidence };
    }
    return {
      scope: scope || "unknown", status: status || "ambiguous",
      allowed: allowed, excluded: excluded, restrictions: restrictions, evidence: evidence
    };
  }

  function residenceText(job) {
    var r = residenceStructured(job);
    var rule = residenceKey(job);
    if (rule === "restricted_time_zones") {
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

  function shiftHasExplicitTz(shift) {
    if (!shift) return false;
    return /\b(eastern|central|mountain|pacific|est|edt|cst|cdt|mst|mdt|pst|pdt)\b/i.test(shift) ||
      /\b(?:\d{1,2}(?::\d{2})?\s*(?:[aApP]\.?[mM]\.?)|\d{1,2}:\d{2})(?:\s*(?:[-\u2013\u2014]|to)\s*\d{1,2}(?::\d{2})?\s*(?:[aApP]\.?[mM]\.?)?)?\s+(?:ET|CT|MT|PT)\b/.test(shift);
  }

  function scheduleText(job) {
    var shift = jobValue(job.shift_text, "");
    var tz = jobValue(job.work_timezone, "");
    if (shift && tz) return shift + " (" + tz + ")";
    if (shift) return shiftHasExplicitTz(shift) ? shift : (shift + " (Time zone not stated)");
    return tz || "";
  }

  function weekendText(job) {
    var rule = String(job.weekend_rule || "unclear");
    if (rule === "required") return "Weekend availability required";
    if (rule === "explicitly_free") return "No weekend requirement stated";
    return "Not stated";
  }

  function decisiveText(job) {
    if (String(job.weekend_rule || "") === "required") return "Weekend availability is required.";
    var rule = String(job.residence_rule || "not_stated");
    if (rule === "required_in_state" || rule === "restricted_states" || rule === "restricted_to_posting_locations" || rule === "restricted_time_zones") {
      var r = residenceText(job);
      if (r !== "Not stated") return "Residence is limited: " + r + ".";
    }
    var experience = jobValue(job.required_experience, "");
    if (experience) return experience;
    return residenceText(job);
  }

  function formatVerified(iso) {
    var t = core.parseTs(iso);
    if (isNaN(t)) return "Not stated";
    var d = new Date(t);
    return MONTHS[d.getUTCMonth()] + " " + d.getUTCDate() + ", " + d.getUTCFullYear();
  }

  function fact(label, valueNode) {
    var wrap = el("div");
    wrap.appendChild(el("dt", "", label));
    var dd = el("dd");
    if (typeof valueNode === "string") dd.textContent = valueNode;
    else dd.appendChild(valueNode);
    wrap.appendChild(dd);
    return wrap;
  }

  function renderJob(job) {
    var rule = job.compact_conflict ? "conflict" : String(job.compact_rule || "unclear");
    if (!COMPACT_RULE_LABELS[rule]) rule = "unclear";
    var card = el("article", "job-row");
    card.setAttribute("data-compact-rule", rule);
    card.setAttribute("data-job-id", String(job.source_job_id || ""));

    var head = el("div", "job-head");
    var left = el("div");
    var employer = el("p", "job-employer", String(job.employer_name || "") + " ");
    employer.appendChild(el("span", "job-id", "Job ID " + String(job.source_job_id || "")));
    left.appendChild(employer);
    var detailPath = jobDetailPath(job);
    var titleEl = el("h3");
    if (detailPath) {
      var titleLink = el("a", "job-detail-link", String(job.title || ""));
      titleLink.setAttribute("href", detailPath);
      titleEl.appendChild(titleLink);
    } else {
      titleEl.textContent = String(job.title || "");
    }
    left.appendChild(titleEl);
    head.appendChild(left);

    var tags = el("div", "job-tags");
    tags.appendChild(el("span", "job-tag is-live", "Verified " + formatVerified(job.last_verified_at)));
    if (job.compact_preferred) tags.appendChild(el("span", "job-flag", "Compact preferred"));
    head.appendChild(tags);
    card.appendChild(head);

    var facts = el("dl", "job-facts");

    var license = el("strong", "", compactRuleLabel(job, rule));
    if (job.compact_preferred) {
      license.appendChild(document.createElement("br"));
      license.appendChild(el("span", "job-license", "Compact preferred (not required)"));
    }
    var specified = jobValue(job.specified_licenses, "");
    if (specified) {
      license.appendChild(document.createElement("br"));
      license.appendChild(el("span", "job-license", specified));
    }
    facts.appendChild(fact("License requirement", license));
    facts.appendChild(fact("Decisive condition", decisiveText(job)));
    var resRule = String(job.residence_rule || "not_stated");
    var resText = residenceText(job);
    var strongRes = resRule === "required_in_state" || resRule === "restricted_states" || String(job.residence_scope || "") === "nlc_states";
    facts.appendChild(fact("Residence", strongRes ? el("strong", "rn-res-strong", resText) : resText));
    var scheduleLine = [scheduleText(job), weekendText(job)].filter(function (s) { return s && s !== "Not stated"; }).join(" \u00b7 ");
    facts.appendChild(fact("Schedule & time zone", scheduleLine || "Not stated"));
    card.appendChild(facts);

    var quote = jobValue(job.license_evidence_short, "");
    if (quote) card.appendChild(el("blockquote", "job-quote", quote));
    if (detailPath) {
      var detailWrap = el("p", "job-detail-links");
      var detailLink = el("a", "job-detail-link", "View job details");
      detailLink.setAttribute("href", detailPath);
      detailWrap.appendChild(detailLink);
      card.appendChild(detailWrap);
    }
    return card;
  }

  function renderJobs(jobs) {
    if (!listEl) return;
    listEl.textContent = "";
    (jobs || []).forEach(function (job) { listEl.appendChild(renderJob(job)); });
  }

  // One shared trust decision with the jobs list and checker: jobs-validity.js
  // evaluatePayload() rejects bad envelopes, empty/degraded supply, empty
  // objects, expired arrays, future verification times and non-https links.
  function payloadTrust(payload, now) {
    if (core && typeof core.evaluatePayload === "function") return core.evaluatePayload(payload, now, ttlMs);
    return null;
  }

  function pickJobs(payload, now) {
    var verdict = payloadTrust(payload, now);
    var source = verdict ? (verdict.usable ? verdict.jobs : []) : core.validJobs(payload && payload.jobs, now, ttlMs);
    var jobs = source.filter(function (j) {
      return j.remote_type === "fully_remote";
    });
    jobs.sort(function (a, b) {
      var ta = core.parseTs(a.last_verified_at);
      var tb = core.parseTs(b.last_verified_at);
      if (tb !== ta) return tb - ta;
      var sa = String(a.source_job_id || "");
      var sb = String(b.source_job_id || "");
      return sb < sa ? -1 : (sb > sa ? 1 : 0);
    });
    var picked = [];
    var seen = {};
    jobs.forEach(function (j) {
      var key = String(j.employer_id || j.employer_name || "");
      if (seen[key]) return;
      seen[key] = true;
      picked.push(j);
    });
    return picked.slice(0, maxItems);
  }

  function scheduleExpiry(jobs) {
    clearExpiry();
    if (!jobs || !jobs.length) return;
    var now = nowMs();
    var nearest = core.nearestExpiry(jobs, now, ttlMs);
    if (nearest === Infinity) return;
    var delay = Math.max(250, Math.min(nearest - now + 50, 2147483000));
    expiryTimer = setTimeout(pruneAndRender, delay);
  }

  function showEmpty() {
    renderJobs([]);
    clearExpiry();
    setStatus("empty", "No verified remote RN roles right now.", "You can still check licensing pathways above or browse the compact directory.");
  }

  function showUnavailable() {
    renderJobs([]);
    clearExpiry();
    setStatus("unavailable", "Verified job summaries are temporarily unavailable.", "No cached or expired postings are shown. The license checker above is unaffected.");
  }

  function showTimeout() {
    renderJobs([]);
    clearExpiry();
    setStatus("timeout", "Live job listings timed out.", "We could not confirm current openings within " + Math.round(timeoutMs / 1000) + " seconds, so none are shown. No cached or expired postings are shown. The license checker above is unaffected.");
  }

  function pruneAndRender() {
    if (!lastPayload) return;
    var picked = pickJobs(lastPayload, nowMs());
    if (picked.length) {
      renderJobs(picked);
      hideStatus();
      scheduleExpiry(picked);
    } else {
      showEmpty();
    }
  }

  function renderPayload(payload) {
    lastPayload = payload;
    var picked = pickJobs(payload, nowMs());
    if (picked.length) {
      renderJobs(picked);
      hideStatus();
      scheduleExpiry(picked);
      return;
    }
    if (payload.status === "degraded" || payload.status === "unavailable") showUnavailable();
    else showEmpty();
  }

  function fetchJobs(force) {
    var now = nowMs();
    if (!force && now - lastFetchAt < 8000) { pruneAndRender(); return; }
    if (inflight) return;
    inflight = true;
    lastFetchAt = now;
    var mySeq = ++requestSeq;
    core.fetchPayload(api, typeof fetch === "function" ? fetch : null, { timeoutMs: timeoutMs })
      .then(function (payload) {
        if (mySeq !== requestSeq) return;
        if (!payload || typeof payload !== "object" || !Array.isArray(payload.jobs)) {
          lastPayload = null;
          showUnavailable();
          return;
        }
        var verdict = payloadTrust(payload, nowMs());
        if (verdict && ["ok", "empty", "no_valid_jobs"].indexOf(verdict.reason) === -1) {
          lastPayload = null;
          showUnavailable();
          return;
        }
        renderPayload(payload);
      })
      .catch(function (err) {
        if (mySeq !== requestSeq) return;
        // Any failed refresh removes every previously shown listing: a job that
        // can no longer be re-confirmed must never keep looking "verified".
        lastPayload = null;
        if (err && err.kind === "not_found") {
          renderJobs([]);
          clearExpiry();
          setStatus("unavailable", "Live job listings are not available in this build.", "No cached postings are shown. The license checker above is unaffected.");
        } else if (err && err.kind === "timeout") {
          showTimeout();
        } else {
          showUnavailable();
        }
      })
      .then(function () { inflight = false; });
  }

  function revalidateOnReturn() {
    if (lastPayload) pruneAndRender();
    fetchJobs(false);
  }

  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible") revalidateOnReturn();
  });
  window.addEventListener("pageshow", function (ev) {
    if (ev && ev.persisted) revalidateOnReturn();
  });
  window.addEventListener("focus", revalidateOnReturn);
  window.addEventListener("online", function () { fetchJobs(true); });
  window.addEventListener("pagehide", function () { clearExpiry(); });

  fetchJobs(true);
  refreshTimer = setInterval(function () { fetchJobs(true); }, refreshMs);
  if (refreshTimer && refreshTimer.unref) refreshTimer.unref();
})();
