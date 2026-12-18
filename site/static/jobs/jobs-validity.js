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

    return new Promise(function (resolve, reject) {
      var settled = false;
      var timedOut = false;
      var timer = null;

      function finish(fn, value) {
        if (settled) return;
        settled = true;
        if (timer !== null && timers.clear) {
          try { timers.clear(timer); } catch (e) { /* ignore */ }
        }
        timer = null;
        fn(value);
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
    nearestExpiry: nearestExpiry,
    timeoutFrom: timeoutFrom,
    fetchPayload: fetchPayload
  };

  root.CompactJobsValidity = core;
  if (typeof module !== "undefined" && module.exports) module.exports = core;
})(typeof window !== "undefined" ? window : this);
