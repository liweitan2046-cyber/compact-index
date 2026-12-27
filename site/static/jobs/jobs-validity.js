/* CompactIndex jobs validity core (shared by /jobs/remote-rn/, the homepage live
 * block and the standalone jobs client).
 *
 * Single source of truth for:
 *   - timestamp parsing
 *   - browser-clock validity: now < valid_until AND now < last_verified_at + TTL
 *   - nearest expiry instant (for automatic removal while a page stays open)
 *   - cache-bypassing same-origin fetch with error classification AND timeout
 *     (AbortController + hard deadline covering both the response headers and
 *     the response body parsing, so a hanging request can never pin a client)
 *
 * No DOM, no browser storage, no network side effects beyond the fetch helper.
 */
(function (root) {
  "use strict";

  var DEFAULT_TTL_HOURS = 48;
  var DEFAULT_TIMEOUT_MS = 10000;

  function parseTs(value) {
    if (!value || typeof value !== "string") return NaN;
    var t = Date.parse(value);
    return isNaN(t) ? NaN : t;
  }

  function ttlMsFrom(hours) {
    var h = Number(hours);
    if (!isFinite(h) || h <= 0) h = DEFAULT_TTL_HOURS;
    return h * 3600 * 1000;
  }

  function jobExpiresAt(job, ttlMs) {
    if (!job || typeof job !== "object") return NaN;
    var vu = parseTs(job.valid_until);
    var lv = parseTs(job.last_verified_at);
    if (isNaN(vu) || isNaN(lv)) return NaN;
    return Math.min(vu, lv + ttlMs);
  }

  function isJobCurrentlyValid(job, now, ttlMs) {
    if (!job || typeof job !== "object") return false;
    var vu = parseTs(job.valid_until);
    var lv = parseTs(job.last_verified_at);
    if (isNaN(vu) || isNaN(lv)) return false;
    var TTL_MS = ttlMs;
    if (now >= vu) return false;
    if (now >= lv + TTL_MS) return false;
    if (!job.title || !job.employer_name || !job.source_job_id || !job.apply_url || !job.canonical_url) return false;
    return true;
  }

  function validJobs(jobs, now, ttlMs) {
    return (jobs || []).filter(function (j) { return isJobCurrentlyValid(j, now, ttlMs); });
  }

  // ---- M3 fix: strict public-payload trust (shared by homepage, jobs list,
  // checker). The API contract (tools/jobs/public_api.py + publish.validate_payload)
  // requires generated_at, valid_until, status, total, employer_count and jobs.
  // A payload is trusted only when its envelope is well formed AND at least one
  // job is a real, currently valid public job. Empty objects, all-expired
  // arrays, empty supply, degraded/unavailable states, unknown statuses,
  // inconsistent totals, future verification times and non-https application
  // links are never treated as verified openings.
  var MAX_CLOCK_SKEW_MS = 5 * 60 * 1000;
  var ALLOWED_PUBLIC_STATUSES = { ok: true, empty: true };

  function isNonEmptyString(value) {
    return typeof value === "string" && value.trim().length > 0;
  }

  function isHttpsUrl(value) {
    if (!isNonEmptyString(value) || value.length > 2048) return false;
    if (/[\s<>"']/.test(value)) return false;
    return /^https:\/\/(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}(?::\d{1,5})?(?:[/?#][^\s<>"']*)?$/i.test(value);
  }

  function ttlMsNorm(ttlMs) {
    var n = Number(ttlMs);
    if (!isFinite(n) || n <= 0) return DEFAULT_TTL_HOURS * 3600 * 1000;
    return n;
  }

  function jobTrusted(job, now, ttlMs) {
    if (!isJobCurrentlyValid(job, now, ttlMs)) return false;
    if (!isNonEmptyString(job.employer_id)) return false;
    if (job.remote_type !== "fully_remote") return false;
    if (!isHttpsUrl(job.apply_url) || !isHttpsUrl(job.canonical_url)) return false;
    var lv = parseTs(job.last_verified_at);
    var vu = parseTs(job.valid_until);
    if (isNaN(lv) || isNaN(vu)) return false;
    // A verification timestamp in the future is not a completed review.
    if (lv > now + MAX_CLOCK_SKEW_MS) return false;
    // The stated deadline must be after the verification instant.
    if (vu <= lv) return false;
    return true;
  }

  function validPublicJobs(jobs, now, ttlMs) {
    if (!Array.isArray(jobs)) return [];
    return jobs.filter(function (j) { return jobTrusted(j, now, ttlMs); });
  }

  function evaluatePayload(payload, now, ttlMs) {
    var ttl = ttlMsNorm(ttlMs);
    var t = (typeof now === "number" && isFinite(now)) ? now : Date.now();
    var out = { usable: false, reason: "invalid_payload", status: "", validCount: 0, jobs: [] };
    if (!payload || typeof payload !== "object" || Array.isArray(payload)) return out;
    out.status = typeof payload.status === "string" ? payload.status : "";
    if (payload.status === "unavailable") {
      out.reason = "unavailable";
      return out;
    }
    // Wave 2: a degraded verification run can still carry currently valid
    // public jobs. Validate the envelope and keep those valid jobs; only an
    // empty/invalid degraded payload stays unusable with reason "degraded".
    var degraded = payload.status === "degraded";
    if (!degraded && !ALLOWED_PUBLIC_STATUSES[payload.status]) {
      out.reason = "unknown_status";
      return out;
    }
    if (!Array.isArray(payload.jobs)) { out.reason = "jobs_not_array"; return out; }
    if (typeof payload.total !== "number" || !isFinite(payload.total) || payload.total !== payload.jobs.length) {
      out.reason = "total_mismatch";
      return out;
    }
    if (typeof payload.employer_count !== "number" || !isFinite(payload.employer_count) || payload.employer_count < 0) {
      out.reason = "employer_count_invalid";
      return out;
    }
    if (!isNonEmptyString(payload.generated_at)) { out.reason = "generated_at_missing"; return out; }
    var gen = parseTs(payload.generated_at);
    if (isNaN(gen)) { out.reason = "generated_at_invalid"; return out; }
    if (gen > t + MAX_CLOCK_SKEW_MS) { out.reason = "generated_at_future"; return out; }
    if (t - gen > ttl) { out.reason = "generated_at_stale"; return out; }
    if (payload.status === "empty") {
      if (payload.jobs.length !== 0) { out.reason = "empty_with_jobs"; return out; }
      out.reason = "empty";
      return out;
    }
    // valid_until is a summary field; each job's own valid_until is checked
    // strictly in jobTrusted(). If the summary is present it must parse.
    if (isNonEmptyString(payload.valid_until) && isNaN(parseTs(payload.valid_until))) {
      out.reason = "valid_until_invalid";
      return out;
    }
    var valid = validPublicJobs(payload.jobs, t, ttl);
    out.validCount = valid.length;
    out.jobs = valid;
    if (!valid.length) {
      out.reason = degraded ? "degraded" : "no_valid_jobs";
      return out;
    }
    out.usable = true;
    out.reason = "ok";
    return out;
  }

  function nearestExpiry(jobs, now, ttlMs) {
    var nearest = Infinity;
    (jobs || []).forEach(function (j) {
      var exp = jobExpiresAt(j, ttlMs);
      if (!isNaN(exp) && exp > now && exp < nearest) nearest = exp;
    });
    return nearest;
  }

  function makeError(message, kind) {
    var e = new Error(message);
    e.kind = kind;
    return e;
  }

  function timerFns() {
    var set = null;
    var clear = null;
    // Never hand out bare window.setTimeout/clearTimeout references: browsers
    // throw "Illegal invocation" when they are called with another `this`.
    if (root && typeof root.setTimeout === "function") set = function (fn, ms) { return root.setTimeout(fn, ms); };
    if (!set && typeof setTimeout === "function") set = function (fn, ms) { return setTimeout(fn, ms); };
    if (root && typeof root.clearTimeout === "function") clear = function (id) { root.clearTimeout(id); };
    if (!clear && typeof clearTimeout === "function") clear = function (id) { clearTimeout(id); };
    return { set: set, clear: clear };
  }

  function abortControllerFor() {
    var AC = null;
    if (root && typeof root.AbortController === "function") AC = root.AbortController;
    else if (typeof AbortController !== "undefined") AC = AbortController;
    if (!AC) return null;
    try { return new AC(); } catch (e) { return null; }
  }

  function timeoutFrom(value) {
    var ms = Number(value);
    if (!isFinite(ms) || ms <= 0) ms = DEFAULT_TIMEOUT_MS;
    return ms;
  }

  /* Fetch the same-origin JSON API with a hard deadline.
   *
   * opts.timeoutMs  deadline in ms (default 10000). Covers connect/headers AND
   *                 body parsing: if either does not settle in time the request
   *                 is aborted (when AbortController exists) and the returned
   *                 promise rejects with err.kind === "timeout".
   * Error kinds: network | timeout | not_found | http | invalid | network.
   * The returned promise always settles (never stays pending), so callers can
   * release their inflight flag in a single finally-style step.
   */
  function fetchPayload(api, fetchImpl, opts) {
    opts = opts || {};
    var f = fetchImpl || root.fetch;
    if (typeof f !== "function") return Promise.reject(makeError("fetch_unavailable", "network"));
    var timeoutMs = timeoutFrom(opts.timeoutMs);
    var controller = abortControllerFor();
    var timers = timerFns();
    var externalSignal = (opts.signal && typeof opts.signal === "object") ? opts.signal : null;
    if (externalSignal && externalSignal.aborted) {
      return Promise.reject(makeError("request_aborted", "aborted"));
    }

    return new Promise(function (resolve, reject) {
      var settled = false;
      var timedOut = false;
      var timer = null;

      function onExternalAbort() {
        if (settled) return;
        if (controller) {
          try { controller.abort(); } catch (e) { /* ignore */ }
        }
        finish(reject, makeError("request_aborted", "aborted"));
      }

      function finish(fn, value) {
        if (settled) return;
        settled = true;
        if (externalSignal && typeof externalSignal.removeEventListener === "function") {
          try { externalSignal.removeEventListener("abort", onExternalAbort); } catch (e) { /* ignore */ }
        }
        if (timer !== null && timers.clear) {
          try { timers.clear(timer); } catch (e) { /* ignore */ }
        }
        timer = null;
        fn(value);
      }

      if (externalSignal && typeof externalSignal.addEventListener === "function") {
        externalSignal.addEventListener("abort", onExternalAbort);
      }

      function timeoutError() {
        return makeError("request_timeout", "timeout");
      }

      if (timers.set) {
        timer = timers.set(function () {
          if (settled) return;
          timedOut = true;
          if (controller) {
            try { controller.abort(); } catch (e) { /* ignore */ }
          }
          finish(reject, timeoutError());
        }, timeoutMs);
      }

      var init = {
        method: "GET",
        cache: "no-store",
        credentials: "omit",
        headers: { "Accept": "application/json" }
      };
      if (controller) init.signal = controller.signal;

      var request;
      try {
        request = f.call(root, api, init);
      } catch (e) {
        finish(reject, makeError("network_error", "network"));
        return;
      }

      Promise.resolve(request).then(function (res) {
        if (settled) return;
        if (!res || typeof res.status !== "number") {
          finish(reject, makeError("invalid_response", "invalid"));
          return;
        }
        if (res.status === 404) {
          finish(reject, makeError("endpoint_not_found", "not_found"));
          return;
        }
        if (!res.ok) {
          finish(reject, makeError("http_" + res.status, "http"));
          return;
        }
        var body;
        try {
          body = res.json();
        } catch (e) {
          finish(reject, makeError("invalid_json", "invalid"));
          return;
        }
        Promise.resolve(body).then(function (data) {
          finish(resolve, data);
        }, function () {
          finish(reject, makeError("invalid_json", "invalid"));
        });
      }, function (err) {
        if (err && err.kind === "timeout") {
          finish(reject, err);
          return;
        }
        var kind = timedOut ? "timeout" : "network";
        finish(reject, makeError(kind === "timeout" ? "request_timeout" : "network_error", kind));
      });
    });
  }

  var core = {
    DEFAULT_TTL_HOURS: DEFAULT_TTL_HOURS,
    DEFAULT_TIMEOUT_MS: DEFAULT_TIMEOUT_MS,
    parseTs: parseTs,
    ttlMsFrom: ttlMsFrom,
    jobExpiresAt: jobExpiresAt,
    isJobCurrentlyValid: isJobCurrentlyValid,
    validJobs: validJobs,
    MAX_CLOCK_SKEW_MS: MAX_CLOCK_SKEW_MS,
    isHttpsUrl: isHttpsUrl,
    jobTrusted: jobTrusted,
    validPublicJobs: validPublicJobs,
    evaluatePayload: evaluatePayload,
    nearestExpiry: nearestExpiry,
    timeoutFrom: timeoutFrom,
    fetchPayload: fetchPayload
  };

  root.CompactJobsValidity = core;
  if (typeof module !== "undefined" && module.exports) module.exports = core;
})(typeof window !== "undefined" ? window : this);
