/* CompactIndex remote RN jobs client (M5.1).
 * - Fetches /api/jobs/remote-rn (same origin).
 * - Re-validates every job's valid_until and last_verified_at + TTL against the
 *   browser clock on every render, so stale CDN/browser caches can never show
 *   expired postings.
 * - Re-checks on pageshow (bfcache), visibilitychange, focus, online, every
 *   5 minutes, and at each job's exact expiry instant.
 * - No browser storage caching of job data.
 * - If this script fails to load, the page shows no job list at all.
 */
(function () {
  "use strict";
  var API = "/api/jobs/remote-rn";
  var TTL_MS = (window.JOBS_CONFIG && window.JOBS_CONFIG.ttlHours ? window.JOBS_CONFIG.ttlHours : 48) * 3600 * 1000;
  var REFRESH_MS = (window.JOBS_CONFIG && window.JOBS_CONFIG.refreshMinutes ? window.JOBS_CONFIG.refreshMinutes : 5) * 60 * 1000;

  var stateEl = document.getElementById("jobs-state");
  var listEl = document.getElementById("jobs-list");
  var metaEl = document.getElementById("jobs-meta");
  var refreshTimer = null;
  var expiryTimer = null;
  var lastFetchAt = 0;
  var inflight = false;
  var lastPayload = null;
  var hasLoadedOnce = false;

  function nowMs() { return Date.now(); }

  function parseTs(s) {
    if (!s || typeof s !== "string") return NaN;
    var t = Date.parse(s);
    return isNaN(t) ? NaN : t;
  }

  function isJobCurrentlyValid(job, now) {
    if (!job || typeof job !== "object") return false;
    var vu = parseTs(job.valid_until);
    var lv = parseTs(job.last_verified_at);
    if (isNaN(vu) || isNaN(lv)) return false;
    if (now >= vu) return false;
    if (now >= lv + TTL_MS) return false;
    if (!job.title || !job.employer_name || !job.source_job_id || !job.apply_url || !job.canonical_url) return false;
    return true;
  }

  function safeHttpsUrl(u) {
    if (typeof u !== "string") return null;
    try {
      var parsed = new URL(u, window.location.origin);
      if (parsed.protocol !== "https:") return null;
      return parsed.href;
    } catch (e) { return null; }
  }

  function setState(kind, title, body) {
    if (!stateEl) return;
    stateEl.setAttribute("data-state", kind);
    stateEl.hidden = false;
    stateEl.textContent = "";
    var h = document.createElement("h2");
    h.textContent = title;
    var p = document.createElement("p");
    p.textContent = body || "";
    stateEl.appendChild(h);
    stateEl.appendChild(p);
  }

  function hideState() {
    if (stateEl) stateEl.hidden = true;
  }

  function compactLabel(job) {
    var rule = job.compact_rule || "unclear";
    var label;
    if (rule === "required") label = "Compact / multistate license required";
    else if (rule === "accepted") label = "Compact license accepted";
    else if (rule === "not_accepted") label = "Compact license not accepted";
    else label = "Compact license requirement unclear";
    if (job.compact_preferred) label += " (preferred)";
    return label;
  }

  function addField(grid, label, value) {
    if (value === null || value === undefined || value === "") value = "Not stated";
    var d = document.createElement("div");
    var dt = document.createElement("dt");
    dt.textContent = label;
    var dd = document.createElement("dd");
    dd.textContent = String(value);
    d.appendChild(dt);
    d.appendChild(dd);
    grid.appendChild(d);
  }

  function renderJobs(jobs) {
    if (!listEl) return;
    listEl.textContent = "";
    jobs.forEach(function (job) {
      var card = document.createElement("article");
      card.className = "job-card";
      card.setAttribute("data-job-id", String(job.source_job_id));

      var h3 = document.createElement("h3");
      h3.textContent = job.title;
      card.appendChild(h3);

      var emp = document.createElement("p");
      emp.className = "employer";
      emp.textContent = job.employer_name + " · Job ID " + job.source_job_id + " · " + (job.role_family || "nursing");
      card.appendChild(emp);

      var grid = document.createElement("dl");
      grid.className = "job-grid";
      addField(grid, "Work arrangement", job.remote_type === "fully_remote" ? "Fully remote (official source confirms)" : job.remote_type);
      addField(grid, "Compact license", compactLabel(job));
      addField(grid, "Specific license requirements", job.specified_licenses);
      addField(grid, "Residence requirement", job.residence_rule + (job.allowed_residence_states && job.allowed_residence_states !== "unknown" ? " (" + job.allowed_residence_states + ")" : ""));
      addField(grid, "Time zone", job.work_timezone);
      addField(grid, "Shift", job.shift_text);
      addField(grid, "Weekends", job.weekend_rule);
      addField(grid, "Required experience", job.required_experience);
      addField(grid, "Preferred experience", job.preferred_experience);
      addField(grid, "Specialty", job.specialty);
      addField(grid, "Travel", job.travel);
      addField(grid, "Salary", job.salary_text);
      addField(grid, "Posted", job.posted_at || "Not stated");
      card.appendChild(grid);

      if (job.license_evidence_short) {
        var q = document.createElement("p");
        q.className = "job-quote";
        q.textContent = "License evidence (official text): \u201C" + job.license_evidence_short + "\u201D";
        card.appendChild(q);
      }

      var links = document.createElement("p");
      links.className = "job-links";
      var canon = safeHttpsUrl(job.canonical_url);
      if (canon) {
        var a1 = document.createElement("a");
        a1.href = canon; a1.rel = "noopener noreferrer nofollow"; a1.target = "_blank";
        a1.textContent = "Official job posting";
        links.appendChild(a1);
      }
      var apply = safeHttpsUrl(job.apply_url);
      if (apply) {
        var a2 = document.createElement("a");
        a2.href = apply; a2.rel = "noopener noreferrer nofollow"; a2.target = "_blank";
        a2.textContent = "Verified application link";
        links.appendChild(a2);
      }
      card.appendChild(links);

      var times = document.createElement("p");
      times.className = "job-times";
      times.textContent = "Last verified: " + job.last_verified_at + " · Listing valid until: " + job.valid_until;
      card.appendChild(times);

      listEl.appendChild(card);
    });
  }

  function renderMeta(payload) {
    if (!metaEl) return;
    metaEl.textContent = "";
    if (payload && payload.status !== "unavailable") {
      var a = document.createElement("span");
      a.textContent = "Data generated: " + (payload.generated_at || "unknown");
      metaEl.appendChild(a);
    }
    var b = document.createElement("span");
    b.textContent = "Verified openings shown: " + ((payload && payload.jobs) ? payload.jobs.length : 0);
    metaEl.appendChild(b);
    if (payload && payload.employer_count) {
      var c = document.createElement("span");
      c.textContent = "Employers: " + payload.employer_count;
      metaEl.appendChild(c);
    }
    var d = document.createElement("span");
    d.textContent = "Checked at: " + new Date().toISOString().replace(/\.\d+Z$/, "Z");
    metaEl.appendChild(d);
  }

  function scheduleExpiry(jobs) {
    if (expiryTimer) { clearTimeout(expiryTimer); expiryTimer = null; }
    if (!jobs || !jobs.length) return;
    var now = nowMs();
    var nearest = Infinity;
    jobs.forEach(function (j) {
      var vu = parseTs(j.valid_until);
      var lv = parseTs(j.last_verified_at);
      var exp = Math.min(vu, lv + TTL_MS);
      if (!isNaN(exp) && exp > now && exp < nearest) nearest = exp;
    });
    if (nearest === Infinity) return;
    var delay = Math.max(250, Math.min(nearest - now + 50, 2147483000));
    expiryTimer = setTimeout(function () {
      pruneAndRender();
    }, delay);
  }

  function pruneAndRender() {
    if (!lastPayload) return;
    var now = nowMs();
    var valid = (lastPayload.jobs || []).filter(function (j) { return isJobCurrentlyValid(j, now); });
    lastPayload.jobs = valid;
    lastPayload.total = valid.length;
    var ids = {};
    valid.forEach(function (j) { ids[j.employer_id || j.employer_name] = true; });
    lastPayload.employer_count = Object.keys(ids).length;
    renderMeta(lastPayload);
    if (valid.length) {
      hideState();
      renderJobs(valid);
      scheduleExpiry(valid);
    } else {
      renderJobs([]);
      if (lastPayload.status === "empty" || hasLoadedOnce) {
        setState("empty", "No verified openings are available right now",
          "Every listing must pass a fresh official-source check and is removed automatically when it expires or is closed. Check the license requirements while you wait.");
      }
      if (expiryTimer) { clearTimeout(expiryTimer); expiryTimer = null; }
    }
  }

  function renderPayload(payload) {
    lastPayload = payload;
    var jobs = (payload.jobs || []).slice();
    var now = nowMs();
    var valid = jobs.filter(function (j) { return isJobCurrentlyValid(j, now); });
    if (valid.length) {
      lastPayload.jobs = valid;
      lastPayload.total = valid.length;
      var emp = {};
      valid.forEach(function (j) { emp[j.employer_id || j.employer_name] = true; });
      lastPayload.employer_count = Object.keys(emp).length;
      hideState();
      renderMeta(lastPayload);
      renderJobs(valid);
      scheduleExpiry(valid);
      return;
    }
    renderJobs([]);
    renderMeta({ generated_at: payload.generated_at || "", jobs: [], employer_count: 0 });
    if (payload.status === "empty" || payload.status === "ok") {
      setState("empty", "No verified openings are available right now",
        "Every listing must pass a fresh official-source check and is removed automatically when it expires or is closed. The Compact Index license checker remains available below.");
    } else if (payload.status === "degraded") {
      setState("unavailable", "Job listings temporarily degraded",
        "The most recent verification run had problems, so no listings can be confirmed right now. The Compact Index license checker remains available below.");
    } else {
      setState("unavailable", "Job listings are temporarily unavailable",
        "We could not confirm current listings. No cached or expired postings are shown. The Compact Index license checker remains available below.");
    }
  }

  function fetchJobs(force) {
    var now = nowMs();
    if (!force && now - lastFetchAt < 8000) { pruneAndRender(); return; }
    if (inflight) return;
    inflight = true;
    lastFetchAt = now;
    fetch(API, { method: "GET", cache: "no-store", credentials: "omit", headers: { "Accept": "application/json" } })
      .then(function (res) {
        if (res.status === 404) {
          var e = new Error("endpoint_not_found"); e.kind = "not_found"; throw e;
        }
        if (!res.ok) {
          var e2 = new Error("http_" + res.status); e2.kind = "http"; throw e2;
        }
        return res.json().catch(function () {
          var e3 = new Error("invalid_json"); e3.kind = "invalid"; throw e3;
        });
      })
      .then(function (payload) {
        hasLoadedOnce = true;
        if (!payload || typeof payload !== "object" || !Array.isArray(payload.jobs)) {
          renderJobs([]); lastPayload = null;
          setState("unavailable", "Job listings are temporarily unavailable",
            "The listings feed returned an unexpected response, so nothing is shown. The license checker below still works.");
          renderMeta({ status: "unavailable", jobs: [] });
          return;
        }
        renderPayload(payload);
      })
      .catch(function (err) {
        hasLoadedOnce = true;
        renderJobs([]);
        lastPayload = null;
        if (expiryTimer) { clearTimeout(expiryTimer); expiryTimer = null; }
        if (err && err.kind === "not_found") {
          setState("unavailable", "Job listings endpoint was not found (404)",
            "This build does not include the live listings feed. No cached postings are shown. The license checker below remains available.");
        } else if (err && err.kind === "invalid") {
          setState("unavailable", "Job listings are temporarily unavailable",
            "The listings feed returned invalid data, so no postings are shown. The license checker below remains available.");
        } else {
          setState("unavailable", "Job listings are temporarily unavailable",
            "We could not reach the verification feed. No cached or expired postings are shown. The license checker below remains available.");
        }
        renderMeta({ status: "unavailable", jobs: [] });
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
    if (ev.persisted) revalidateOnReturn();
  });
  window.addEventListener("focus", revalidateOnReturn);
  window.addEventListener("online", function () { fetchJobs(true); });
  window.addEventListener("pagehide", function () {
    if (expiryTimer) { clearTimeout(expiryTimer); expiryTimer = null; }
  });

  fetchJobs(true);
  refreshTimer = setInterval(function () { fetchJobs(true); }, REFRESH_MS);
  if (refreshTimer && refreshTimer.unref) refreshTimer.unref();
})();
