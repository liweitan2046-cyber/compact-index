/* Compact Index — map navigation + interstate practice checker */
(function () {
  "use strict";

  var DATA_URL = "/assets/data/checker.json";
  var STATUS_WORD = {
    active: "Active",
    implementing: "Enacted — Not Yet Issuing",
    pending_legislation: "Pending Legislation",
    not_member: "Not a Member"
  };
  var STATUS_SHORT = {
    active: "active",
    implementing: "enacted but not yet issuing",
    pending_legislation: "pending legislation",
    not_member: "not a member"
  };
  var PRESETS = [
    { id: "tx-ca-nursing", compact: "nlc", home: "TX", target: "CA" },
    { id: "ny-fl-psypact", compact: "psypact", home: "NY", target: "FL" },
    { id: "tx-co-counseling", compact: "counseling", home: "TX", target: "CO" },
    { id: "tx-fl-nursing", compact: "nlc", home: "TX", target: "FL" },
    { id: "ca-tx-medicine", compact: "imlc", home: "CA", target: "TX" },
    { id: "oh-fl-social-work", compact: "social-work", home: "OH", target: "FL" }
  ];
  var ELIGIBILITY_NOTE = "Your eligibility depends on your license, residence and the applicable compact requirements. Confirm your authorization with the relevant board before practicing.";
  // F04 (M1.3): the home-state hint must match the selected compact's logic.
  var HOME_HINTS = {
    "": "Your license state is where you hold an active license. For the NLC, this is your primary residence state. Under the NLC, your primary state of residence determines eligibility, and a single-state RN license is not the same as an NLC multistate license.",
    nlc: "For the NLC, this is your primary residence state. Under the NLC, your primary state of residence determines eligibility, and a single-state RN license is not the same as an NLC multistate license.",
    psypact: "For PSYPACT, this is the state where you hold your home-state license.",
    counseling: "For the Counseling Compact, this is the state that issued your license.",
    "social-work": "For the Social Work Compact, this is the state that issued your license.",
    pt: "For the PT Compact, this is the state that issued your license.",
    imlc: "For the IMLC, this is your State of Principal License (SPL)."
  };

  function esc(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  // Single, uniform HTML anchor generator (double-quoted attributes, fixed
  // attribute order). Policy links and the contextual jobs entry both use it,
  // so the regression harness can parse every anchor the same way instead of
  // depending on a quoting style.
  function anchorTag(href, innerHtml) {
    return '<a href="' + esc(href) + '">' + innerHtml + '</a>';
  }

  // -------------------------------------------------------------------------
  // M3: contextual remote RN jobs entry after a valid cross-state NLC result.
  // The mode and route come only from the page's [data-checker-jobs] JSON
  // (written from build.py jobs_mode()); nothing is hardcoded per page.
  // -------------------------------------------------------------------------
  var jobsContextSeq = 0;

  function readJobsConfig() {
    try {
      if (typeof document === "undefined" || !document.querySelector) return null;
      var el = document.querySelector("[data-checker-jobs]");
      if (!el) return null;
      var raw = el.textContent || "";
      var cfg = JSON.parse(raw);
      if (!cfg || typeof cfg !== "object") return null;
      if (cfg.mode !== "sample" && cfg.mode !== "live") return null;
      if (typeof cfg.page !== "string" || !/^\/(?!\/)/.test(cfg.page)) return null;
      return cfg;
    } catch (err) { return null; }
  }

  function canShowJobsContext(result, compact, cfg) {
    if (!cfg || (cfg.mode !== "sample" && cfg.mode !== "live")) return false;
    if (!compact || compact.slug !== "nlc") return false;
    if (!result || (result.type !== "yes" && result.type !== "no" && result.type !== "not-yet")) return false;
    return true;
  }

  // Per-outcome copy. The compact pathway conclusion above is never changed:
  // - yes: compare employer conditions after a possible multistate pathway.
  // - no: neutral entry; employers may still require a separate state license.
  // - not-yet: neutral research entry; the current status stays as shown.
  // Sample mode always says these are dated historical research examples.
  function jobsContextContent(cfg, result) {
    var kind = result.type;
    if (cfg.mode === "sample") {
      var sampleCopy = "Historical research examples from official employer postings, not live openings. These roles may have closed." +
        (cfg.sampleDateText ? " Examples checked " + cfg.sampleDateText + "." : "");
      if (kind === "yes") {
        return {
          label: "Compare example RN job requirements",
          title: "RN Job Examples",
          copy: sampleCopy,
          note: "A compact pathway is a license rule, not an employer hiring decision. Employers may add their own license, residency and schedule requirements."
        };
      }
      if (kind === "no") {
        return {
          label: "See how example employers state license requirements",
          title: "RN Job Examples (separate from this result)",
          copy: "This example view does not change the compact pathway result above. " + sampleCopy,
          note: "Employers may still require a separate state license or add residency and schedule conditions. These dated examples are not an employment offer or a pathway to practice."
        };
      }
      return {
        label: "See how example employers state license requirements",
        title: "RN Job Examples (separate from this status)",
        copy: "This example view does not change the current compact status above. " + sampleCopy,
        note: "Employers may still require a separate state license or add residency and schedule conditions. These dated examples do not mean the compact is in effect or that practice authority is open."
      };
    }
    if (kind === "yes") {
      return {
        label: "Compare remote RN job requirements",
        title: "Remote RN job requirements",
        copy: "Check how employers describe license requirements, residency restrictions and schedules.",
        note: "A compact pathway is a license rule, not an employer hiring decision. Employers may add their own license, residency and schedule requirements."
      };
    }
    if (kind === "no") {
      return {
        label: "Check whether employers require a separate state license",
        title: "Employer requirements are separate from this pathway result",
        copy: "A compact pathway is not available for this state pair. Employers may still require a separate state license or add residency and schedule conditions; see how remote RN postings describe them.",
        note: "This does not change the compact pathway result above and does not imply extra practice authority or an employment offer."
      };
    }
    return {
      label: "Research employer license and schedule requirements",
      title: "Employer requirements are separate from this status",
      copy: "The compact pathway is not yet available for this state pair. Remote RN postings may still list state licenses, residency limits or schedule requirements; see how employers describe them.",
      note: "This does not change the status above: the compact is not yet issuing or available for this state pair, and this entry does not mean practice authority is open."
    };
  }

  function jobsContextMarkup(cfg, result, compact, home, target) {
    if (!canShowJobsContext(result, compact, cfg)) return "";
    if (!home || !target || home.code === target.code) return "";
    var content = jobsContextContent(cfg, result);
    return '<div class="result-jobs" data-jobs-context="' + esc(cfg.mode) + '" data-jobs-kind="' + esc(result.type) + '">' +
      '<p class="result-jobs-title">' + esc(content.title) + '</p>' +
      '<p class="result-jobs-copy">' + esc(content.copy) + '</p>' +
      '<p class="result-jobs-note">' + esc(content.note) + '</p>' +
      '<p class="result-jobs-link">' + anchorTag(cfg.page, esc(content.label) + ' &rarr;') + '</p>' +
      '</div>';
  }

  // Trust check delegates to the shared jobs-validity.js core loaded on the
  // page (live builds only). Without that core the answer is conservatively
  // "not available": no dynamic recommendation is shown and the policy
  // result above stays intact.
  function jobsPayloadTrusted(payload, ttlMs, now) {
    var core = (typeof window !== "undefined" && window && window.CompactJobsValidity) ? window.CompactJobsValidity : null;
    if (!core || typeof core.evaluatePayload !== "function") return false;
    var verdict = core.evaluatePayload(payload,
      (typeof now === "number" && isFinite(now)) ? now : Date.now(),
      (typeof ttlMs === "number" && isFinite(ttlMs) && ttlMs > 0) ? ttlMs : 48 * 3600 * 1000);
    return !!(verdict && verdict.usable === true && verdict.validCount >= 1);
  }

  // Wave 2: cache the /api/jobs/remote-rn availability probe for ~60s in
  // memory so re-rendering results does not refetch on every click. The
  // regression harness resets this cache between mocked API states.
  var JOBS_PROBE_TTL_MS = 60 * 1000;
  var jobsProbeCache = { api: "", available: false, expires: 0 };

  function resetJobsProbeCache() {
    jobsProbeCache = { api: "", available: false, expires: 0 };
  }

  function jobsAvailable(cfg, done) {
    var core = (typeof window !== "undefined" && window && window.CompactJobsValidity) ? window.CompactJobsValidity : null;
    if (!core || typeof core.fetchPayload !== "function" || typeof core.evaluatePayload !== "function") { done(false); return; }
    var api = cfg.api || "/api/jobs/remote-rn";
    var nowMs = Date.now();
    if (jobsProbeCache.api === api && nowMs < jobsProbeCache.expires) {
      done(jobsProbeCache.available);
      return;
    }
    var timeoutMs = Number(cfg.timeoutMs);
    if (!isFinite(timeoutMs) || timeoutMs <= 0) timeoutMs = 10000;
    var ttlMs = (typeof core.ttlMsFrom === "function") ? core.ttlMsFrom(cfg.ttlHours) : 48 * 3600 * 1000;
    function remember(available) {
      jobsProbeCache = { api: api, available: !!available, expires: Date.now() + JOBS_PROBE_TTL_MS };
      done(!!available);
    }
    core.fetchPayload(api, typeof fetch === "function" ? fetch : null, { timeoutMs: timeoutMs }).then(
      function (payload) { remember(jobsPayloadTrusted(payload, ttlMs)); },
      function () { remember(false); }
    );
  }

  function attachJobsContext(container, seq, result, compact, home, target, cfg) {
    if (!canShowJobsContext(result, compact, cfg)) return;
    var markup = jobsContextMarkup(cfg, result, compact, home, target);
    if (!markup) return;
    if (cfg.mode === "sample") {
      container.insertAdjacentHTML("beforeend", markup);
      container.setAttribute("data-jobs-context", "sample");
      return;
    }
    var expectedType = result.type;
    container.setAttribute("data-jobs-context", "pending");
    jobsAvailable(cfg, function (available) {
      if (seq !== jobsContextSeq) return;
      if (container.getAttribute("data-result-type") !== expectedType) return;
      if (container.getAttribute("data-jobs-context") !== "pending") return;
      if (!available) {
        container.setAttribute("data-jobs-context", "unavailable");
        return;
      }
      container.insertAdjacentHTML("beforeend", markup);
      container.setAttribute("data-jobs-context", "live");
    });
  }

  function articleShort(compact) {
    var label = compact.short_name;
    if (label === "NLC" || label === "IMLC" || "AEIOU".indexOf(label.charAt(0).toUpperCase()) !== -1) return "an " + label;
    return "a " + label;
  }

  function articleShortCap(compact) {
    var label = compact.short_name;
    if (label === "NLC" || label === "IMLC" || "AEIOU".indexOf(label.charAt(0).toUpperCase()) !== -1) return "An " + label;
    return "A " + label;
  }

  function unitLabel(slug) {
    if (slug === "nlc" || slug === "social-work") return "multistate license";
    if (slug === "psypact") return "PSYPACT authorization";
    if (slug === "counseling") return "privilege to practice";
    if (slug === "pt") return "compact privilege";
    return "expedited license";
  }

  function isNoEndorsementRoute(rec) {
    return !!rec && rec.route_type === "independent_application_no_endorsement";
  }

  function isEndorsementRoute(rec) {
    return !!rec && rec.route_type === "endorsement";
  }

  function hasRouteRecord(rec) {
    return !!(rec && rec.route_type && rec.endorsement_url);
  }

  function detailHref(compact, rec) {
    return "/compacts/" + compact.slug + "/" + rec.state_slug + "/";
  }

  function recordLink(compact, rec) {
    return { label: compact.short_name + " " + rec.name + " record", href: detailHref(compact, rec) };
  }

  function compactLink(compact) {
    return { label: "All " + compact.short_name + " states", href: "/compacts/" + compact.slug + "/" };
  }

  function officialLinkLabel(compact, rec) {
    if (isNoEndorsementRoute(rec)) {
      return compact.slug === "counseling" ? "Review " + rec.name + " LPC requirements" : "Review " + rec.name + " application requirements";
    }
    if (rec.entry_type === "path_selector" && rec.entry_label) return rec.entry_label;
    if (rec.entry_type === "fee_schedule") return "Open " + rec.name + " official fee schedule";
    if (rec.entry_type === "requirements") return "Open " + rec.name + " license requirements";
    if (isEndorsementRoute(rec)) return "Open " + rec.name + " official endorsement application";
    return "Open " + rec.name + " state license application";
  }

  function targetEntryLink(compact, target) {
    if (hasRouteRecord(target)) {
      return { label: officialLinkLabel(compact, target), href: target.endorsement_url };
    }
    return { label: "Open " + target.name + " " + compact.short_name + " record", href: detailHref(compact, target) };
  }

  function dedupeLinks(links) {
    var seen = {};
    var out = [];
    (links || []).forEach(function (link) {
      if (!link || !link.href || !link.label) return;
      var href = String(link.href);
      if (!href || href === "undefined" || href === "null") return;
      if (seen[href]) return;
      seen[href] = true;
      out.push({ label: String(link.label), href: href });
    });
    return out;
  }

  function licenseSuffix(compact) {
    return compact && compact.slug === "counseling" ? " for LPCs" : "";
  }

  function independentApplicationCopy(compact, rec) {
    var licenseWord = licenseSuffix(compact);
    var board = rec.board_name ? " (" + rec.board_name + ")" : "";
    return rec.name + " does not offer licensure by endorsement" + licenseWord + ". The " + rec.name + " licensing board" + board + " publishes application requirements for applicants licensed in another jurisdiction; review the board's instructions before providing services.";
  }

  function targetRoutePhrase(compact, target) {
    if (target.entry_type === "path_selector" && target.entry_note) {
      var pathNote = target.entry_note;
      return pathNote.charAt(0).toLowerCase() + pathNote.slice(1) + " The official path comparison page is linked below.";
    }
    var tail = target.entry_type === "fee_schedule"
      ? "the board's official fee schedule is linked below."
      : "the board's verified application requirements page is linked below.";
    if (isEndorsementRoute(target)) {
      return "apply to the " + target.name + " licensing board for a single-state license by endorsement; " + tail;
    }
    if (target.route_type === "single_state_application") {
      var note = target.endorsement_note
        ? " The official page also describes a conditional endorsement provision; review the target record for the official conditions."
        : "";
      return "apply to the " + target.name + " licensing board under its state license application requirements." + note + " " + tail.charAt(0).toUpperCase() + tail.slice(1);
    }
    return "apply to the " + target.name + " licensing board under its own state license application requirements; " + tail;
  }

  // Destination state explicitly states it does not offer licensure by endorsement.
  function targetNoEndorsementResult(compact, home, target) {
    var suffix = licenseSuffix(compact);
    var verdict = "No — " + target.name + " does not offer licensure by endorsement" + suffix;
    var copy;
    if (home.status === "active") {
      copy = articleShortCap(compact) + " " + unitLabel(compact.slug) + " from " + home.name + " does not authorize practice in " + target.name + ". " + independentApplicationCopy(compact, target);
    } else if (home.status === "not_member") {
      copy = home.name + " is not a member of the " + compact.name + ", and " + independentApplicationCopy(compact, target);
    } else {
      copy = home.name + " is " + STATUS_SHORT[home.status] + " under the " + compact.name + ", and " + independentApplicationCopy(compact, target);
    }
    copy += " To practice in " + target.name + ", review the " + target.name + " board's application requirements for applicants licensed in another jurisdiction.";
    return {
      type: "no",
      verdict: verdict,
      copy: copy,
      note: target.name + " is not a member of the " + compact.name + " and does not offer licensure by endorsement" + suffix + ". The target state board controls its own licensure requirements; compact rules do not apply there.",
      links: dedupeLinks([targetEntryLink(compact, target), recordLink(compact, target), recordLink(compact, home), compactLink(compact)])
    };
  }

  // Home state does not participate in the compact (no compact pathway can start there).
  // The result stays focused on the target state and never substitutes a home-state board link.
  function homeNoEndorsementResult(compact, home, target) {
    var homeLimit = home.name + " is not a member of the " + compact.name + " and does not offer licensure by endorsement" + licenseSuffix(compact) + ".";
    var unit = unitLabel(compact.slug);
    var verdict;
    var copy;
    if (target.status === "implementing") {
      verdict = "No pathway yet — " + home.name + " is not a " + compact.short_name + " state, and " + target.name + " is not yet issuing";
      copy = homeLimit + " " + target.name + " has enacted the " + compact.name + " but is not yet issuing, so no compact " + unit + " connects " + home.name + " to " + target.name + ". To practice in " + target.name + ", apply to the " + target.name + " licensing board under its own state license requirements.";
    } else if (target.status === "pending_legislation") {
      verdict = "No — " + home.name + " is not a " + compact.short_name + " state, and legislation is pending in " + target.name;
      copy = homeLimit + " " + target.name + " has pending " + compact.short_name + " legislation and is not yet a member. No compact " + unit + " connects these states. To practice in " + target.name + ", apply to the " + target.name + " licensing board under its own state license requirements.";
    } else if (target.status === "not_member") {
      verdict = "No — " + home.name + " is not a " + compact.short_name + " state, so no compact pathway to " + target.name + " is available";
      if (hasRouteRecord(target)) {
        copy = homeLimit + " A " + home.name + " license cannot support a compact " + unit + " to practice in " + target.name + ". To practice in " + target.name + ", " + targetRoutePhrase(compact, target);
      } else {
        copy = homeLimit + " A " + home.name + " license cannot support a compact " + unit + " to practice in " + target.name + ". Verify the " + target.name + " licensing board's independent application requirements for out-of-state practitioners before providing services.";
      }
    } else {
      verdict = "No — " + home.name + " is not a " + compact.short_name + " state, so no compact pathway to " + target.name + " is available";
      copy = homeLimit + " A " + home.name + " license cannot support a compact " + unit + " to practice in " + target.name + ". To practice in " + target.name + ", apply to the " + target.name + " licensing board under its own state license requirements.";
    }
    var links = [targetEntryLink(compact, target)];
    if (hasRouteRecord(target)) links.push(recordLink(compact, target));
    links.push(recordLink(compact, home), compactLink(compact));
    return {
      type: "no",
      verdict: verdict,
      copy: copy,
      note: homeLimit + " The target state's board controls its own licensure requirements.",
      links: dedupeLinks(links)
    };
  }

  function yesCopy(compact, home, target) {
    if (compact.slug === "nlc") {
      return "A multistate license may be available through your primary residence state, " + home.name + ". NLC multistate licenses require primary residence in an active NLC state and an active multistate license; once issued, the multistate license is recognized in other active NLC states, including " + target.name + ". Confirm your multistate license status and primary residence with your home-state board of nursing.";
    }
    if (compact.slug === "psypact") {
      return "Using your " + home.name + " license, you may apply to the PSYPACT Commission for an Authority to Practice Interjurisdictional Telepsychology (APIT) for telepsychology into " + target.name + ", or a Temporary Authorization to Practice (TAP) for temporary in-person practice in " + target.name + ". APIT and TAP have separate eligibility and practice rules; confirm which authorization fits your practice and verify the authorization before providing services.";
    }
    if (compact.slug === "counseling") {
      return "Apply for a Counseling Compact privilege to practice in " + target.name + " through CompactConnect using your home-state " + home.name + " license. The privilege requires a qualifying home-state license and must be issued for the target state before you practice there; confirm the privilege status in your CompactConnect account and with the " + target.name + " board.";
    }
    if (compact.slug === "pt") {
      return "Purchase a PT Compact privilege for " + target.name + " through the PT Compact portal using your active " + home.name + " license. You must hold a qualifying license, meet the compact's privilege requirements for " + target.name + ", and pass any jurisprudence exam the state requires; confirm the privilege and exam requirement before practicing.";
    }
    if (compact.slug === "imlc") {
      var imlcCopy = "Use your active " + home.name + " license as your State of Principal License to apply for an IMLC Letter of Qualification (LOQ), then obtain a separate " + target.name + " license through the expedited pathway. The IMLC requires an SPL-eligible license and an LOQ, and the " + target.name + " medical board still issues the individual state license.";
      if (target.special_role === "non_spl_member") {
        imlcCopy += " Within the IMLC, " + target.name + " can issue a license but cannot serve as your State of Principal License.";
      }
      return imlcCopy;
    }
    if (compact.slug === "social-work") {
      return "Apply for a Social Work Compact multistate license through your " + home.name + " licensing board using your " + home.name + " license. Both " + home.name + " and " + target.name + " are active Social Work Compact states, so the multistate license authorizes practice in other active member states; confirm that your multistate license has been issued and is active before practicing in " + target.name + ".";
    }
    return "Apply for the compact " + unitLabel(compact.slug) + " through your " + home.name + " licensing board before practicing in " + target.name + ".";
  }

  function buildResult(compact, home, target) {
    var h = home, t = target;
    var unit = unitLabel(compact.slug);
    var aShort = articleShort(compact);

    if (h.code === t.code) {
      return {
        type: "same_state",
        verdict: "Same state selected — no interstate pathway to check",
        copy: "You selected " + h.name + " as both the home state and the target state. The cross-state compact pathway does not apply to a same-state selection. Change the target state to check a different state, or open the " + h.name + " record for state licensing information.",
        note: "A same-state selection never produces a compact practice result, regardless of " + compact.short_name + " membership or active status.",
        links: dedupeLinks([recordLink(compact, h), compactLink(compact)])
      };
    }

    // Destination state explicitly offers no endorsement route (e.g., Texas LPC counseling).
    if (isNoEndorsementRoute(t)) {
      return targetNoEndorsementResult(compact, h, t);
    }

    // Home state explicitly offers no endorsement route (e.g., Texas LPC counseling).
    // Explain the home-state limit and keep every primary action focused on the target state.
    if (isNoEndorsementRoute(h)) {
      return homeNoEndorsementResult(compact, h, t);
    }

    if (compact.slug === "imlc" && h.status === "active" && h.special_role === "non_spl_member") {
      if (t.status !== "active") {
        // Wave 2: a non-SPL home state combined with a target state that is
        // not active in the IMLC needs both facts stated, plus the target
        // record link — the old branch only blamed the home state's SPL role.
        var imlcTargetStep = hasRouteRecord(t)
          ? targetRoutePhrase(compact, t)
          : "verify the " + t.name + " medical board's independent application requirements for out-of-state physicians.";
        return {
          type: "no",
          verdict: "No — " + h.name + " cannot serve as State of Principal License (non-SPL IMLC state), and " + t.name + " is " + STATUS_SHORT[t.status] + " under the IMLC",
          copy: "Within the IMLC, " + h.name + " can issue a license but cannot serve as your State of Principal License (SPL). " + t.name + " is " + STATUS_SHORT[t.status] + " under the IMLC, so no active IMLC pathway connects " + h.name + " to " + t.name + ". To practice in " + t.name + ", " + imlcTargetStep,
          note: "Within the IMLC, a non-SPL member state can issue licenses, but it cannot serve as a physician's State of Principal License. Non-active target states do not issue IMLC licenses, so the IMLC cannot provide a pathway there.",
          links: dedupeLinks([targetEntryLink(compact, t), recordLink(compact, t), recordLink(compact, h), compactLink(compact)])
        };
      }
      return {
        type: "no",
        verdict: "No — " + h.name + " cannot serve as State of Principal License (non-SPL IMLC state)",
        copy: "Within the IMLC, " + h.name + " can issue a license but cannot serve as your State of Principal License (SPL). It cannot accept a Letter of Qualification (LOQ) application as a State of Principal License. You need a qualifying license in another SPL-eligible IMLC state to obtain an LOQ before requesting licenses in other IMLC states. Physicians can also verify the state medical board's independent traditional application pathway; the IMLC is not the only route to a state license.",
        note: "Within the IMLC, a non-SPL member state can issue licenses, but it cannot serve as a physician's State of Principal License.",
        links: dedupeLinks([targetEntryLink(compact, t), recordLink(compact, h), compactLink(compact)])
      };
    }

    if (h.status === "active" && t.status === "active") {
      return {
        type: "yes",
        verdict: "A compact pathway may be available from " + h.name + " to " + t.name + ".",
        copy: yesCopy(compact, h, t),
        note: ELIGIBILITY_NOTE + (compact.slug === "imlc"
          ? " IMLC issues a Letter of Qualification; each target state board still issues its own license."
          : " The target state must be active for this compact."),
        links: dedupeLinks([recordLink(compact, t), recordLink(compact, h), compactLink(compact)])
      };
    }

    if (t.status === "not_member" && h.status !== "active") {
      var combinedVerdict;
      if (h.status === "implementing") {
        combinedVerdict = "No pathway yet — " + t.name + " is not a member, and " + h.name + " is not yet issuing";
      } else {
        combinedVerdict = "No — " + t.name + " is not a member, and " + h.name + " is " + STATUS_SHORT[h.status];
      }
      var targetStep = hasRouteRecord(t)
        ? targetRoutePhrase(compact, t)
        : "verify the " + t.name + " licensing board's independent application requirements for out-of-state practitioners.";
      var combinedLinks = [targetEntryLink(compact, t)];
      if (hasRouteRecord(t)) combinedLinks.push(recordLink(compact, t));
      combinedLinks.push(recordLink(compact, h), compactLink(compact));
      return {
        type: "no",
        verdict: combinedVerdict,
        copy: h.name + " is " + STATUS_SHORT[h.status] + " under " + compact.name + ", while " + t.name + " is not a member. No compact " + unit + " connects these states. To practice in " + t.name + ", " + targetStep,
        note: "Compact rules do not apply in non-member states; confirm the target board's independent application requirements.",
        links: dedupeLinks(combinedLinks)
      };
    }

    if (t.status === "not_member") {
      var verdictNM = "No — " + t.name + " is not " + aShort + " state";
      var copyNM;
      if (hasRouteRecord(t)) {
        copyNM = articleShortCap(compact) + " " + unit + " from " + h.name + " does not authorize practice in " + t.name + ". To practice in " + t.name + ", " + targetRoutePhrase(compact, t);
      } else {
        copyNM = articleShortCap(compact) + " " + unit + " from " + h.name + " does not authorize practice in " + t.name + ". Verify the " + t.name + " licensing board's independent application requirements for out-of-state practitioners before providing services.";
      }
      var linksNM = [targetEntryLink(compact, t)];
      if (hasRouteRecord(t)) linksNM.push(recordLink(compact, t));
      linksNM.push(recordLink(compact, h), compactLink(compact));
      return {
        type: "no",
        verdict: verdictNM,
        copy: copyNM,
        note: "Non-membership is not a ban on practice. It means the compact pathway does not apply; the target board controls state licensure.",
        links: dedupeLinks(linksNM)
      };
    }

    if (h.status !== "active") {
      var verdictHome, copyHome;
      if (h.status === "implementing") {
        if (compact.slug === "psypact") {
          verdictHome = "Not yet — " + h.name + " has enacted PSYPACT, but it is not yet effective";
          copyHome = h.name + " has enacted PSYPACT, but the law is not yet effective there. A " + h.name + " license cannot currently support a PSYPACT authorization, so practice in " + t.name + " under PSYPACT is not yet available.";
        } else if (compact.slug === "social-work") {
          var swImplementing = (compact.counts && compact.counts.implementing) || 35;
          verdictHome = "Not yet — " + h.name + " has enacted the Social Work Compact, but licenses are not yet being issued";
          copyHome = h.name + " is among the " + swImplementing + " states that have enacted the Social Work Compact, but no state is issuing multistate licenses yet. You cannot use a compact multistate license until implementation is complete.";
        } else {
          verdictHome = "Not yet — " + h.name + " has enacted " + compact.short_name + ", but is not yet issuing";
          copyHome = h.name + " has passed the compact, but it is not yet active. A license from " + h.name + " cannot currently support a compact " + unit + " for practice in " + t.name + ".";
        }
      } else if (h.status === "pending_legislation") {
        verdictHome = "Not yet — legislation is pending in " + h.name;
        copyHome = h.name + " has not enacted " + compact.name + ". No compact " + unit + " can be issued from " + h.name + " while legislation is pending.";
      } else {
        if (t.status === "implementing") {
          verdictHome = "No — " + h.name + " is not a member, and " + t.name + " is still implementing";
          copyHome = h.name + " is not a member of " + compact.name + ", and " + t.name + " has enacted the compact but is not yet issuing. No compact " + unit + " connects " + h.name + " to " + t.name + ". A single-state license from the " + t.name + " board would be required.";
        } else if (t.status === "pending_legislation") {
          verdictHome = "No — " + h.name + " is not a member, and " + t.name + " legislation is pending";
          copyHome = h.name + " is not a member of " + compact.name + ", and " + t.name + " has not enacted it. No compact " + unit + " connects " + h.name + " to " + t.name + ".";
        } else {
          verdictHome = "No — " + h.name + " is not a member of " + compact.short_name;
          copyHome = h.name + " is not a member of " + compact.name + ". A " + h.name + " license cannot be used to obtain a compact " + unit;
          if (compact.slug === "imlc") {
            copyHome += ", and it cannot serve as an IMLC State of Principal License. A " + t.name + " license would require the standard " + t.name + " application pathway.";
          } else {
            copyHome += " for practice in " + t.name + ". You would need to meet the " + t.name + " board's own licensure requirements.";
          }
        }
      }
      var linksHome = [targetEntryLink(compact, t)];
      if (hasRouteRecord(t)) linksHome.push(recordLink(compact, t));
      linksHome.push(recordLink(compact, h), compactLink(compact));
      return {
        type: h.status === "implementing" || h.status === "pending_legislation" ? "not-yet" : "no",
        verdict: verdictHome,
        copy: copyHome,
        note: "Enacted legislation and operational authority are different. Check the official state board or commission before relying on any compact pathway.",
        links: dedupeLinks(linksHome)
      };
    }

    if (t.status === "implementing") {
      var notYetCopy;
      if (compact.slug === "social-work") {
        notYetCopy = t.name + " has enacted the Social Work Compact, but multistate licenses are not yet being issued in any state. A " + h.name + " multistate license cannot yet be used in " + t.name + ".";
      } else if (compact.slug === "psypact") {
        notYetCopy = t.name + " has enacted PSYPACT, but the law is not yet effective. A " + h.name + " PSYPACT authorization cannot yet be used to practice into " + t.name + ".";
      } else {
        notYetCopy = t.name + " has enacted " + compact.name + ", but it is not yet issuing or accepting compact " + unit + "s. A " + h.name + " compact " + unit + " cannot yet be used in " + t.name + ".";
      }
      var linksNotYet = [targetEntryLink(compact, t)];
      if (hasRouteRecord(t)) linksNotYet.push(recordLink(compact, t));
      linksNotYet.push(recordLink(compact, h), compactLink(compact));
      return {
        type: "not-yet",
        verdict: "Not yet — " + t.name + " has enacted " + compact.short_name + ", but is not yet issuing",
        copy: notYetCopy,
        note: "Keep the enacted status separate from active practice authority. Wait for the official commission or board to confirm that issuance has begun.",
        links: dedupeLinks(linksNotYet)
      };
    }

    var linksPending = [targetEntryLink(compact, t)];
    if (hasRouteRecord(t)) linksPending.push(recordLink(compact, t));
    linksPending.push(recordLink(compact, h), compactLink(compact));
    return {
      type: "not-yet",
      verdict: "Not yet — legislation is pending in " + t.name,
      copy: t.name + " has pending " + compact.short_name + " legislation and is not yet a member. Compact practice authority is not available in " + t.name + " at this time.",
      note: "Pending legislation can change; confirm the current status on the official commission site before applying.",
      links: dedupeLinks(linksPending)
    };
  }

  // B01: optional NLC explanation only. The policy verdict, copy and links from
  // buildResult() are never changed; this note is appended inside the result card
  // after the policy links and before the contextual jobs entry.
  function nlcLicenseNote(compact, home, target, result, licenseValue) {
    if (!compact || compact.slug !== "nlc") return "";
    if (result && result.type === "same_state") return "";
    if (licenseValue !== "single_state" && licenseValue !== "multistate") return "";
    if (!home || !target) return "";
    var homeActive = home.status === "active";
    var targetActive = target.status === "active";
    if (licenseValue === "single_state") {
      if (homeActive && targetActive && result && result.type === "yes") {
        return "A single-state RN license does not authorize multistate practice under the NLC. Your primary state of residence, " + home.name +
          ", is an active NLC state: first confirm with the " + home.name +
          " board of nursing whether you can upgrade to an NLC multistate license, or apply to the " + target.name +
          " board of nursing for a single-state license by endorsement.";
      }
      return "A single-state RN license authorizes practice only in the state that issued it. Follow the official " + target.name +
        " requirements shown in the result above before practicing there.";
    }
    if (homeActive && targetActive) {
      return "An NLC multistate license is issued through your primary state of residence. Confirm that your multistate license is still active and unencumbered, and that your primary state of residence has not moved away from " + home.name + ".";
    }
    if (!homeActive) {
      return "An NLC multistate license depends on keeping your primary state of residence in an active NLC state. " + home.name +
        " is " + (STATUS_SHORT[home.status] || home.status) + " under the NLC. If your primary residence has moved to a non-active state, check your license status with that state's board of nursing.";
    }
    return "Confirm that your NLC multistate license is still active and unencumbered and that your primary state of residence is unchanged, then follow the " + target.name + " status shown above.";
  }

  // V2-NEXT-STEP-GUIDES-CTA: render-only next-step card for no-effective-pathway
  // results. buildResult() policy verdicts, copy and links are never changed.
  // Wave 2: adds IL RN, MA RN and TX LPC free guides; when the target state
  // has no endorsement route (independent_application_no_endorsement, TX LPC)
  // the card never pitches the paid "25-route tracker" Playbook.
  function nextStepPlaybookHtml(result, compact, home, target) {
    if (!result || (result.type !== "no" && result.type !== "not-yet")) return "";
    if (!compact || !home || !target) return "";
    var noEndorsementTarget = isNoEndorsementRoute(target);
    var guide = null;
    if (compact.slug === "nlc" && target.code === "CA") {
      guide = {
        href: "/guides/california-rn-endorsement/",
        label: "California RN license by endorsement checklist"
      };
    } else if (compact.slug === "nlc" && target.code === "NY") {
      guide = {
        href: "/guides/new-york-rn-endorsement/",
        label: "New York RN endorsement: Form 1 guide"
      };
    } else if (compact.slug === "nlc" && target.code === "IL") {
      guide = {
        href: "/guides/illinois-rn-license-endorsement/",
        label: "Illinois RN license endorsement guide"
      };
    } else if (compact.slug === "nlc" && target.code === "MA") {
      guide = {
        href: "/guides/massachusetts-rn-license-endorsement/",
        label: "Massachusetts RN license endorsement guide"
      };
    } else if (compact.slug === "counseling" && target.code === "TX") {
      guide = {
        href: "/guides/texas-lpc-license-requirements/",
        label: "Texas LPC license requirements guide"
      };
    } else if (compact.slug === "social-work") {
      guide = {
        href: "/guides/social-work-compact-2027-timeline/",
        label: "Social Work Compact 2027 timeline and state routes"
      };
    }
    var copy;
    if (noEndorsementTarget) {
      copy = "There is no effective multistate pathway for " + esc(home.name) + " to " + esc(target.name) +
        " under the " + esc(compact.short_name) +
        ", and " + esc(target.name) + " does not offer licensure by endorsement" + licenseSuffix(compact) +
        ". Before paying, check the target state board's official independent application requirements and document checklist. " +
        "This card does not confirm eligibility or an approval outcome; state board fees are separate, and the public data on Compact Index stays free.";
    } else {
      copy = "There is no effective multistate pathway for " + esc(home.name) + " to " + esc(target.name) +
        " under the " + esc(compact.short_name) +
        ". Before paying, check the target state board's official single-state or endorsement checklist for the order of steps and documents. " +
        "This card does not confirm eligibility or an approval outcome; state board fees are separate, and the public data on Compact Index stays free.";
    }
    var endorsementLine = /\bby endorsement\b/i.test((result.copy || "") + " " + (result.verdict || ""))
      ? '<p class="result-next-step-endorsement">Endorsement means applying for a single-state license using your active out-of-state license.</p>'
      : '';
    var pricingLine = noEndorsementTarget
      ? ""
      : '<p class="result-next-step-actions">Optional offline workbook: ' + anchorTag("/pricing/", "Compare the $39 State-to-State Playbook &amp; 25-route tracker &rarr;") + '</p>';
    var guideLine = guide
      ? '<p class="result-next-step-guide">Free official-source guide: ' + anchorTag(guide.href, esc(guide.label) + " &rarr;") + '</p>'
      : '';
    return '<div class="result-next-step" data-checker-next-step>' +
      '<p class="result-next-step-title">Before you pay state board fees</p>' +
      '<p class="result-next-step-copy">' + copy + '</p>' +
      endorsementLine +
      guideLine +
      pricingLine +
      '</div>';
  }

  function renderResult(container, result, compact, home, target, nlcLicense) {
    container.hidden = false;
    container.setAttribute("data-result-type", result.type);
    var seq = ++jobsContextSeq;
    container.setAttribute("data-jobs-context", "");
    var tagText = result.type === "yes"
      ? "Possible compact pathway"
      : (result.type === "no"
        ? "No compact pathway"
        : (result.type === "same_state" ? "Same state selected" : "Not yet available"));
    var chips = '<div class="result-statuses">' +
      '<span class="result-status-chip"><b>' + esc(home.name) + '</b><span class="badge badge-' + esc(home.status) + '">' + esc(STATUS_WORD[home.status]) + '</span></span>' +
      '<span class="result-status-chip"><b>' + esc(target.name) + '</b><span class="badge badge-' + esc(target.status) + '">' + esc(STATUS_WORD[target.status]) + '</span></span>' +
      '</div>';
    var unique = dedupeLinks(result.links);
    var links = '<div class="result-links">' + unique.map(function (l) {
      return anchorTag(l.href, esc(l.label) + ' &rarr;');
    }).join("") + '</div>';
    var nlcNote = nlcLicenseNote(compact, home, target, result, nlcLicense);
    var nlcNoteHtml = nlcNote
      ? '<div class="result-nlc-license" data-checker-nlc-license-note><p class="result-nlc-license-title">NLC license check</p><p class="result-nlc-license-copy">' + esc(nlcNote) + '</p></div>'
      : '';
    var nextStepHtml = nextStepPlaybookHtml(result, compact, home, target);
    container.innerHTML =
      '<div class="result-top"><span class="result-tag res-' + esc(result.type) + '">' + esc(tagText) + '</span><span class="result-tag" style="margin-left:auto;text-transform:none;letter-spacing:0;font-weight:650;">' + esc(compact.short_name) + ' &middot; ' + esc(home.code) + ' &rarr; ' + esc(target.code) + '</span></div>' +
      '<p class="result-verdict">' + esc(result.verdict) + '</p>' +
      '<p class="result-copy">' + esc(result.copy) + '</p>' +
      chips +
      (result.note ? '<p class="result-note">' + esc(result.note) + '</p>' : '') +
      links + nlcNoteHtml + nextStepHtml;
    var cfg = readJobsConfig();
    if (cfg) attachJobsContext(container, seq, result, compact, home, target, cfg);
  }

  function setPresetState(form, presetId) {
    var buttons = form.querySelectorAll("[data-preset]");
    for (var i = 0; i < buttons.length; i++) {
      var on = buttons[i].getAttribute("data-preset") === presetId;
      buttons[i].setAttribute("aria-pressed", on ? "true" : "false");
      buttons[i].style.borderColor = on ? "#0c6b63" : "";
      buttons[i].style.background = on ? "#e2f0ec" : "";
      buttons[i].style.color = on ? "#084b46" : "";
    }
  }

  function initChecker(data) {
    var compacts = {};
    data.compacts.forEach(function (c) { compacts[c.slug] = c; });
    var records = {};
    data.records.forEach(function (r) { records[r.compact_slug + "|" + r.state_code] = r; });
    var stateByCode = {};
    var stateBySlug = {};
    data.states.forEach(function (s) {
      stateByCode[s.code] = s;
      if (s.slug) stateBySlug[String(s.slug).toLowerCase()] = s;
    });

    var forms = document.querySelectorAll("[data-checker]");
    if (!forms.length) return;
    for (var i = 0; i < forms.length; i++) {
      setupForm(forms[i], compacts, records, stateByCode, stateBySlug);
    }
    try { document.documentElement.setAttribute("data-checker-ready", "1"); } catch (err) { /* noop */ }
  }

  function setupForm(form, compacts, records, stateByCode, stateBySlug) {
    stateBySlug = stateBySlug || {};
    var compactSel = form.querySelector("[data-checker-compact]");
    var homeSel = form.querySelector("[data-checker-home]");
    var targetSel = form.querySelector("[data-checker-target]");
    var resultBox = form.querySelector("[data-checker-result]");
    var initialHint = form.querySelector("[data-checker-hint]");
    var hintEl = form.querySelector("[data-checker-home-hint]");
    var homeLabel = form.querySelector("[data-checker-home-label]");
    var nlcField = form.querySelector("[data-checker-nlc-license]");
    var nlcSel = form.querySelector("[data-checker-nlc-license-select]");
    if (!compactSel || !homeSel || !targetSel || !resultBox) return;

    function syncHomeHint() {
      if (!hintEl) return;
      var slug = compactSel.value || "";
      hintEl.textContent = HOME_HINTS[slug] || HOME_HINTS[""];
    }

    function syncNlcLicense(resetValue) {
      var isNlc = compactSel.value === "nlc";
      if (homeLabel) homeLabel.textContent = isNlc ? "Primary state of residence" : "State where you hold a license";
      if (nlcField) nlcField.hidden = !isNlc;
      if (nlcSel) {
        if (!isNlc || resetValue) nlcSel.value = "";
      }
    }

    function syncCompactUi(resetNlc) {
      syncHomeHint();
      syncNlcLicense(resetNlc);
    }

    function showInitialHint(text) {
      if (initialHint) {
        initialHint.hidden = false;
        if (text) initialHint.textContent = text;
      }
    }

    function hideInitialHint() {
      if (initialHint) initialHint.hidden = true;
    }

    function lookup(compactSlug, stateCode) {
      var base = records[compactSlug + "|" + stateCode];
      var st = stateByCode[stateCode];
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

    function resolveStateParam(raw) {
      var value = String(raw == null ? "" : raw).trim();
      if (!value) return "";
      var upper = value.toUpperCase();
      if (stateByCode[upper]) return upper;
      var lower = value.toLowerCase();
      if (stateBySlug[lower]) return stateBySlug[lower].code || "";
      return "";
    }

    function canonicalQuery() {
      var slug = String(compactSel.value || "").trim().toLowerCase();
      var homeCode = String(homeSel.value || "").toUpperCase();
      var targetCode = String(targetSel.value || "").toUpperCase();
      if (!compacts[slug] || !stateByCode[homeCode] || !stateByCode[targetCode]) return "";
      return "?compact=" + encodeURIComponent(slug) +
        "&home=" + encodeURIComponent(homeCode) +
        "&target=" + encodeURIComponent(targetCode);
    }

    function checkerPath() {
      var action = form.getAttribute("action") || "";
      if (action && action.charAt(0) === "/") return action;
      try { return (window.location && window.location.pathname) || "/tools/checker/"; }
      catch (err) { return "/tools/checker/"; }
    }

    function partialQuery() {
      var slug = String(compactSel.value || "").trim().toLowerCase();
      if (!compacts[slug]) return "";
      var parts = ["compact=" + encodeURIComponent(slug)];
      var homeCode = String(homeSel.value || "").toUpperCase();
      var targetCode = String(targetSel.value || "").toUpperCase();
      if (stateByCode[homeCode]) parts.push("home=" + encodeURIComponent(homeCode));
      if (stateByCode[targetCode]) parts.push("target=" + encodeURIComponent(targetCode));
      return "?" + parts.join("&");
    }

    function syncUrl() {
      // Wave 2 (#06): a complete query is canonical; an incomplete selection
      // keeps only still-valid leading parameters (or a clean pathname) so a
      // refresh can never revive a previous result from stale URL params.
      var query = canonicalQuery() || partialQuery();
      try {
        if (typeof window === "undefined" || !window.history || typeof window.history.replaceState !== "function") return;
        var loc = window.location || {};
        if (loc.search === query) return;
        // Keep the current pathname (for example "/" on the home page), hash
        // and history state; never rewrite the address bar to /tools/checker/.
        // Only the Copy link action uses the canonical checker path.
        var path = loc.pathname || "/";
        window.history.replaceState(window.history.state || null, "", path + query + (loc.hash || ""));
      } catch (err) { /* history unavailable */ }
    }

    function stickyOcclusionBottom() {
      var safeTop = 116;
      try {
        if (typeof document === "undefined" || typeof document.querySelector !== "function") return safeTop;
        var selectors = [".site-header", ".page-jump-bar"];
        for (var i = 0; i < selectors.length; i++) {
          var el = document.querySelector(selectors[i]);
          if (!el || typeof el.getBoundingClientRect !== "function") continue;
          var rect = el.getBoundingClientRect();
          if (!rect || typeof rect.bottom !== "number" || typeof rect.height !== "number" || rect.height <= 0) continue;
          var style = (typeof window !== "undefined" && window && typeof window.getComputedStyle === "function")
            ? window.getComputedStyle(el)
            : null;
          if (style && style.position !== "sticky" && style.position !== "fixed") continue;
          if (rect.bottom > safeTop) safeTop = Math.ceil(rect.bottom);
        }
      } catch (err) { /* layout unavailable */ }
      return safeTop;
    }

    // Wave 2 (#05): keep the result box below both sticky bars on mobile and
    // only scroll when it is actually obscured or outside the viewport.
    function scrollResultIntoView() {
      try {
        if (!resultBox || resultBox.hidden) return;
        if (typeof resultBox.getBoundingClientRect !== "function") return;
        if (typeof window === "undefined" || !window) return;
        var rect = resultBox.getBoundingClientRect();
        if (!rect || typeof rect.top !== "number" || typeof rect.bottom !== "number") return;
        var viewH = window.innerHeight || (document.documentElement && document.documentElement.clientHeight) || 0;
        var topLimit = stickyOcclusionBottom();
        var obscured = rect.top < topLimit;
        var belowViewport = viewH > 0 && rect.bottom > viewH;
        if (!obscured && !belowViewport) return;
        var currentY = typeof window.scrollY === "number" ? window.scrollY : (window.pageYOffset || 0);
        var targetY = Math.max(0, Math.floor(currentY + rect.top - topLimit));
        if (typeof window.scrollTo === "function") {
          try {
            window.scrollTo({ top: targetY, left: 0, behavior: "instant" });
          } catch (err2) {
            window.scrollTo(0, targetY);
          }
          return;
        }
        if (typeof resultBox.scrollIntoView === "function") resultBox.scrollIntoView({ block: "start" });
      } catch (err) { /* layout unavailable */ }
    }

    function isCompleteSelection() {
      var slug = String(compactSel.value || "").trim().toLowerCase();
      var homeCode = String(homeSel.value || "").trim().toUpperCase();
      var targetCode = String(targetSel.value || "").trim().toUpperCase();
      return !!(compacts[slug] && stateByCode[homeCode] && stateByCode[targetCode]);
    }

    // P2-04: after a partial deep link prefill (e.g. ?compact=nlc&target=CA),
    // choosing the last missing field must evaluate immediately instead of
    // waiting for a form submit.
    var partialPending = false;

    function run(presetId) {
      var slug = compactSel.value;
      var homeCode = homeSel.value;
      var targetCode = targetSel.value;
      var compact = compacts[slug];
      var h = lookup(slug, homeCode);
      var t = lookup(slug, targetCode);
      if (!compact || !h || !t) {
        partialPending = false;
        jobsContextSeq++;
        resultBox.setAttribute("data-result-type", "idle");
        resultBox.setAttribute("data-jobs-context", "");
        resultBox.innerHTML = "";
        resultBox.hidden = true;
        showInitialHint("Choose a compact, home state, and target state to see the pathway.");
        syncUrl();
        return;
      }
      partialPending = false;
      var result = buildResult(compact, h, t);
      var nlcLicense = (compact.slug === "nlc" && nlcSel) ? nlcSel.value : "";
      renderResult(resultBox, result, compact, h, t, nlcLicense);
      hideInitialHint();
      form.dataset.touched = "true";
      setPresetState(form, presetId || "");
      syncUrl();
    }

    // Preserve any pre-selected DOM values (including the NLC license select)
    // until applyLocation() decides based on the URL.
    syncCompactUi(false);
    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      run("");
      scrollResultIntoView();
    });
    [compactSel, homeSel, targetSel].forEach(function (sel) {
      sel.addEventListener("change", function () {
        setPresetState(form, "");
        clearCopyStatus();
        if (sel === compactSel) syncHomeHint();
        if (sel === compactSel) syncNlcLicense(false);
        if (sel === homeSel) syncNlcLicense(true);
        syncToolsUi();
        if (form.dataset.touched === "true") {
          run("");
          scrollResultIntoView();
        } else if (partialPending && isCompleteSelection()) {
          run("");
          scrollResultIntoView();
        }
      });
    });
    if (nlcSel) {
      nlcSel.addEventListener("change", function () {
        setPresetState(form, "");
        clearCopyStatus();
        if (form.dataset.touched === "true") run("");
      });
    }
    var buttons = form.querySelectorAll("[data-preset]");
    for (var b = 0; b < buttons.length; b++) {
      buttons[b].addEventListener("click", function (ev) {
        ev.preventDefault();
        var id = this.getAttribute("data-preset");
        var preset = PRESETS.filter(function (p) { return p.id === id; })[0];
        if (!preset) return;
        compactSel.value = preset.compact;
        homeSel.value = preset.home;
        targetSel.value = preset.target;
        clearCopyStatus();
        syncToolsUi();
        syncCompactUi(true);
        run(preset.id);
        scrollResultIntoView();
      });
    }

    // Partial deep-link support:
    //   ?compact=nlc
    //   ?compact=nlc&home=TX
    //   ?compact=nlc&target=CA   (home stays on the placeholder; never auto-select Texas)
    //   ?compact=nlc&home=TX&target=CA (runs automatically)
    // The same routine restores the view on back/forward and bfcache pageshows.
    function applyLocation(fromHistory) {
      try {
        var params = new URLSearchParams(window.location.search);
        var rawCompact = params.get("compact");
        var rawHome = params.get("home");
        var rawTarget = params.get("target");
        var hasAnyParam = rawCompact !== null || rawHome !== null || rawTarget !== null;
        if (!hasAnyParam && !fromHistory) {
          partialPending = false;
          // Wave 2: first load with a clean URL keeps any DOM selections
          // already present (form restoration or server-rendered values).
          syncCompactUi(false);
          syncToolsUi();
          if (compactSel.value && homeSel.value && targetSel.value &&
              compacts[compactSel.value] && stateByCode[homeSel.value] && stateByCode[targetSel.value]) {
            run("");
          }
          return;
        }
        var qpCompact = String(rawCompact || "").trim().toLowerCase();
        var qpHome = resolveStateParam(rawHome);
        var qpTarget = resolveStateParam(rawTarget);
        var hasCompact = !!compacts[qpCompact];
        var hasHome = !!stateByCode[qpHome];
        var hasTarget = !!stateByCode[qpTarget];
        compactSel.value = hasCompact ? qpCompact : "";
        homeSel.value = hasCompact && hasHome ? qpHome : "";
        targetSel.value = hasCompact && hasTarget ? qpTarget : "";
        syncCompactUi(true);
        syncToolsUi();
        clearCopyStatus();
        if (hasCompact && hasHome && hasTarget) {
          partialPending = false;
          run("");
          return;
        }
        partialPending = true;
        jobsContextSeq++;
        setPresetState(form, "");
        form.dataset.touched = "";
        resultBox.setAttribute("data-jobs-context", "");
        resultBox.setAttribute("data-result-type", "idle");
        resultBox.innerHTML = "";
        if (hasCompact && hasTarget && !hasHome) {
          resultBox.hidden = false;
          hideInitialHint();
          resultBox.innerHTML = '<div class="result-top"><span class="result-tag res-same_state">Choose your home state</span></div>' +
            '<p class="result-verdict">One more state needed</p>' +
            '<p class="result-copy">Compact and target state are prefilled. Select your home state (where you hold your license) to see the pathway.</p>';
        } else if (hasCompact) {
          resultBox.hidden = true;
          showInitialHint("Choose a home state and target state to see the pathway.");
        } else {
          resultBox.hidden = true;
          showInitialHint("Choose a profession, your license state, and a target state to see the pathway.");
        }
      } catch (err) { /* no query support in this browser */ }
    }

    function resetForm() {
      jobsContextSeq++;
      partialPending = false;
      compactSel.value = "";
      homeSel.value = "";
      targetSel.value = "";
      form.dataset.touched = "";
      setPresetState(form, "");
      resultBox.hidden = true;
      resultBox.setAttribute("data-result-type", "idle");
      resultBox.setAttribute("data-jobs-context", "");
      resultBox.innerHTML = "";
      clearCopyStatus();
      if (initialHint) {
        initialHint.hidden = false;
        initialHint.textContent = "Choose a profession, your license state, and a target state to see the pathway.";
      }
      syncCompactUi(true);
      syncToolsUi();
      try {
        if (window.history && window.history.replaceState) window.history.replaceState(null, "", window.location.pathname);
      } catch (err) { /* ignore */ }
    }
    function fallbackCopy(text) {
      try {
        if (typeof document === "undefined" || typeof document.createElement !== "function") return false;
        var area = document.createElement("textarea");
        area.value = text;
        area.setAttribute("readonly", "");
        area.style.position = "fixed";
        area.style.top = "-1000px";
        if (!document.body) return false;
        document.body.appendChild(area);
        if (typeof area.select === "function") area.select();
        var ok = document.execCommand && document.execCommand("copy");
        document.body.removeChild(area);
        return !!ok;
      } catch (err) { return false; }
    }

    var swapBtn = null;
    var copyBtn = null;
    var copyStatus = null;
    try {
      if (typeof document !== "undefined" && typeof document.createElement === "function") {
        var tools = document.createElement("div");
        tools.className = "checker-tools";
        tools.setAttribute("data-checker-tools", "");
        swapBtn = document.createElement("button");
        swapBtn.type = "button";
        swapBtn.className = "btn btn-ghost checker-swap";
        swapBtn.setAttribute("data-checker-swap", "");
        swapBtn.textContent = "Swap states";
        copyBtn = document.createElement("button");
        copyBtn.type = "button";
        copyBtn.className = "btn btn-ghost checker-copy";
        copyBtn.setAttribute("data-checker-copy", "");
        copyBtn.textContent = "Copy link";
        copyStatus = document.createElement("span");
        copyStatus.className = "checker-copy-status";
        copyStatus.setAttribute("data-checker-copy-status", "");
        copyStatus.setAttribute("role", "status");
        copyStatus.setAttribute("aria-live", "polite");
        tools.appendChild(swapBtn);
        tools.appendChild(copyBtn);
        tools.appendChild(copyStatus);
        var rowAnchor = homeSel.parentNode && homeSel.parentNode.parentNode ? homeSel.parentNode.parentNode : null;
        if (rowAnchor && rowAnchor.parentNode) {
          rowAnchor.parentNode.insertBefore(tools, rowAnchor.nextSibling);
        } else if (resultBox.parentNode) {
          resultBox.parentNode.insertBefore(tools, resultBox);
        }
      }
    } catch (err) { /* optional controls */ }

    function syncToolsUi() {
      if (!swapBtn) return;
      var emptySwap = !homeSel.value && !targetSel.value;
      swapBtn.disabled = emptySwap;
      if (emptySwap) swapBtn.setAttribute("aria-disabled", "true");
      else swapBtn.removeAttribute("aria-disabled");
    }

    function clearCopyStatus() {
      if (copyStatus) copyStatus.textContent = "";
    }

    if (swapBtn) {
      swapBtn.addEventListener("click", function (ev) {
        ev.preventDefault();
        var homeValue = homeSel.value;
        var targetValue = targetSel.value;
        if (!homeValue && !targetValue) return;
        homeSel.value = targetValue;
        targetSel.value = homeValue;
        if (homeSel.value !== homeValue) {
          // Wave 2 (#07): the primary residence state changed, so an NLC
          // single-state/multistate answer from the previous home state is
          // stale and must be reset before re-running.
          syncNlcLicense(true);
        }
        setPresetState(form, "");
        clearCopyStatus();
        syncToolsUi();
        if (compactSel.value && homeSel.value && targetSel.value) {
          form.dataset.touched = "true";
          run("");
          scrollResultIntoView();
        } else if (form.dataset.touched === "true") {
          run("");
          scrollResultIntoView();
        }
      });
    }

    if (copyBtn) {
      copyBtn.addEventListener("click", function (ev) {
        ev.preventDefault();
        var query = canonicalQuery();
        var path = checkerPath();
        var origin = "";
        try {
          origin = (window.location && window.location.origin) || "";
          if (!origin && window.location && window.location.protocol && window.location.host) {
            origin = window.location.protocol + "//" + window.location.host;
          }
        } catch (err) { origin = ""; }
        var text = origin + path + (query || "");
        function report(ok) {
          if (!copyStatus) return;
          copyStatus.textContent = ok ? "Link copied" : "Copy failed: copy the address bar URL";
        }
        try {
          if (typeof navigator !== "undefined" && navigator && navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
            navigator.clipboard.writeText(text).then(function () { report(true); }, function () { report(fallbackCopy(text)); });
            return;
          }
        } catch (err) { /* use fallback */ }
        report(fallbackCopy(text));
      });
    }

    var resetBtn = form.querySelector("[data-checker-reset]");
    if (resetBtn) resetBtn.addEventListener("click", function (ev) {
      ev.preventDefault();
      resetForm();
    });

    applyLocation();

    if (typeof window !== "undefined" && window && typeof window.addEventListener === "function") {
      window.addEventListener("popstate", function () { applyLocation(true); });
      window.addEventListener("pageshow", function (ev) { if (ev && ev.persisted) applyLocation(true); });
    }
  }

  var started = false;
  function start() {
    if (started) return;
    started = true;
    fetch(DATA_URL)
      .then(function (r) {
        if (!r.ok) throw new Error("data request failed");
        return r.json();
      })
      .then(initChecker)
      .catch(function () {
        try { document.documentElement.setAttribute("data-checker-ready", "error"); } catch (err) { /* noop */ }
        var boxes = document.querySelectorAll("[data-checker-result]");
        for (var i = 0; i < boxes.length; i++) {
          boxes[i].hidden = false;
          boxes[i].setAttribute("data-result-type", "idle");
          boxes[i].innerHTML = '<p class="result-copy">Interactive results are temporarily unavailable. Use the state-by-state tables on this page or open the <a href="/states/">state index</a>.</p>';
        }
        var hints = document.querySelectorAll("[data-checker-hint]");
        for (var h = 0; h < hints.length; h++) hints[h].hidden = true;
      });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
