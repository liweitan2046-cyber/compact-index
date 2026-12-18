/* CompactIndex jobs validity core (shared by /jobs/remote-rn/ and the homepage live block).
 *
 * Single source of truth for:
 *   - timestamp parsing
 *   - browser-clock validity: now < valid_until AND now < last_verified_at + TTL
 *   - nearest expiry instant (for automatic removal while a page stays open)
 *   - cache-bypassing same-origin fetch with error classification
 *
 * No DOM, no browser storage, no network side effects beyond the fetch helper.
 */
(function (root) {
  "use strict";

  var DEFAULT_TTL_HOURS = 48;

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

  function fetchPayload(api, fetchImpl) {
    var f = fetchImpl || root.fetch;
    if (typeof f !== "function") {
      var missing = new Error("fetch_unavailable");
      missing.kind = "network";
      return Promise.reject(missing);
    }
    return f(api, { method: "GET", cache: "no-store", credentials: "omit", headers: { "Accept": "application/json" } })
      .then(function (res) {
        if (res.status === 404) {
          var e = new Error("endpoint_not_found");
          e.kind = "not_found";
          throw e;
        }
        if (!res.ok) {
          var e2 = new Error("http_" + res.status);
          e2.kind = "http";
          throw e2;
        }
        return res.json().catch(function () {
          var e3 = new Error("invalid_json");
          e3.kind = "invalid";
          throw e3;
        });
      });
  }

  var core = {
    DEFAULT_TTL_HOURS: DEFAULT_TTL_HOURS,
    parseTs: parseTs,
    ttlMsFrom: ttlMsFrom,
    jobExpiresAt: jobExpiresAt,
    isJobCurrentlyValid: isJobCurrentlyValid,
    validJobs: validJobs,
    nearestExpiry: nearestExpiry,
    fetchPayload: fetchPayload
  };

  root.CompactJobsValidity = core;
  if (typeof module !== "undefined" && module.exports) module.exports = core;
})(typeof window !== "undefined" ? window : this);
