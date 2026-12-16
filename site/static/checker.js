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

  function esc(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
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

  function independentApplicationCopy(compact, rec) {
    var licenseWord = compact.slug === "counseling" ? " for LPCs" : "";
    var board = rec.board_name ? " (" + rec.board_name + ")" : "";
    return rec.name + " does not offer licensure by endorsement" + licenseWord + ". The " + rec.name + " licensing board" + board + " publishes application requirements for applicants licensed in another jurisdiction; review the board's instructions before providing services.";
  }

  function noEndorsementResult(compact, home, target, links) {
    var isTarget = isNoEndorsementRoute(target);
    var rec = isTarget ? target : home;
    var verdict = "No — " + rec.name + " does not offer licensure by endorsement for LPCs";
    var copy, note;
    if (isTarget) {
      var lead = home.status === "active"
        ? articleShortCap(compact) + " " + unitLabel(compact.slug) + " from " + home.name + " does not authorize practice in " + target.name + ". "
        : home.name + " is " + STATUS_SHORT[home.status] + " under " + compact.name + ", while " + target.name + " is not a member. ";
      copy = lead + independentApplicationCopy(compact, target);
      note = target.name + " is not a member of the " + compact.name + ". The " + target.name + " board publishes an independent application pathway; compact rules do not apply there.";
    } else {
      copy = home.name + " is not a member of the " + compact.name + ". " + independentApplicationCopy(compact, home) + " ";
      if (target.status === "active") {
        copy += "A " + target.name + " license would require meeting the " + target.name + " board's own licensure requirements.";
      } else if (target.status === "implementing") {
        copy += target.name + " has enacted the compact but is not yet issuing, so no compact " + unitLabel(compact.slug) + " connects " + home.name + " to " + target.name + ".";
      } else if (target.status === "pending_legislation") {
        copy += target.name + " has pending legislation and is not yet a member.";
      } else {
        copy += "Compact rules do not apply between these states.";
      }
      note = home.name + " is not a member of the " + compact.name + ". The " + home.name + " board publishes an independent application pathway.";
    }
    return {
      type: "no",
      verdict: verdict,
      copy: copy,
      note: note,
      links: links.concat([{ label: "Review Texas LPC requirements", href: rec.endorsement_url }])
    };
  }

  function buildResult(compact, home, target) {
    var h = home, t = target;
    var unit = unitLabel(compact.slug);
    var aShort = articleShort(compact);
    var links = [
      { label: compact.short_name + " " + h.name + " record", href: "/compacts/" + compact.slug + "/" + h.state_slug + "/" },
      { label: compact.short_name + " " + t.name + " record", href: "/compacts/" + compact.slug + "/" + t.state_slug + "/" }
    ];
    var compactLink = { label: "All " + compact.short_name + " states", href: "/compacts/" + compact.slug + "/" };

    if (h.code === t.code) {
      return {
        type: "same_state",
        verdict: "Same state selected — no interstate pathway to check",
        copy: "You selected " + h.name + " as both the home state and the target state. The cross-state compact pathway does not apply to a same-state selection. Change the target state to check a different state, or open the " + h.name + " record for state licensing information.",
        note: "A same-state selection never produces a compact practice result, regardless of " + compact.short_name + " membership or active status.",
        links: links.concat([compactLink])
      };
    }

    if (compact.slug === "counseling" && (isNoEndorsementRoute(h) || isNoEndorsementRoute(t))) {
      return noEndorsementResult(compact, h, t, links);
    }

    if (compact.slug === "imlc" && h.status === "active" && h.special_role === "non_spl_member") {
      return {
        type: "no",
        verdict: "No — " + h.name + " cannot serve as State of Principal License (non-SPL IMLC state)",
        copy: "Within the IMLC, " + h.name + " can issue a license but cannot serve as your State of Principal License (SPL). It cannot accept a Letter of Qualification (LOQ) application as a State of Principal License. You need a qualifying license in another SPL-eligible IMLC state to obtain an LOQ before requesting licenses in other IMLC states. Physicians can also verify the state medical board's independent traditional application pathway; the IMLC is not the only route to a state license.",
        note: "Within the IMLC, a non-SPL member state can issue licenses, but it cannot serve as a physician's State of Principal License.",
        links: links.concat([compactLink])
      };
    }

    if (h.status === "active" && t.status === "active") {
      var copyYes;
      if (compact.slug === "nlc") {
        copyYes = "A multistate license issued by " + h.name + " is recognized in other active NLC states, including " + t.name + ". Confirm your multistate license status with your home-state board of nursing.";
      } else if (compact.slug === "psypact") {
        copyYes = "You can apply to the PSYPACT Commission for an Authority to Practice Interjurisdictional Telepsychology (APIT) or a Temporary Authorization to Practice (TAP) using your " + h.name + " license, then practice into " + t.name + ".";
      } else if (compact.slug === "counseling") {
        copyYes = "Apply for a Counseling Compact privilege to practice in " + t.name + " through CompactConnect using your " + h.name + " license.";
      } else if (compact.slug === "pt") {
        copyYes = "Purchase a PT Compact privilege for " + t.name + " through the PT Compact portal using your active " + h.name + " license.";
      } else if (compact.slug === "imlc") {
        copyYes = "Use your active " + h.name + " license as your State of Principal License to apply for an IMLC Letter of Qualification, then obtain a separate " + t.name + " license through the expedited pathway.";
        if (t.special_role === "non_spl_member") {
          copyYes += " Within the IMLC, " + t.name + " can issue a license but cannot serve as your State of Principal License.";
        }
      } else {
        copyYes = "Apply for the compact " + unit + " through your " + h.name + " licensing board before practicing in " + t.name + ".";
      }
      return {
        type: "yes",
        verdict: "Yes — compact pathway available from " + h.name + " to " + t.name,
        copy: copyYes,
        note: compact.slug === "imlc"
          ? "IMLC issues a Letter of Qualification; each target state board still issues its own license."
          : "The target state must be active for this compact; verify your authorization before providing services.",
        links: links.concat([compactLink])
      };
    }

    if (t.status === "not_member" && h.status !== "active") {
      var combinedVerdict;
      if (h.status === "implementing") {
        combinedVerdict = "No pathway yet — " + t.name + " is not a member, and " + h.name + " is not yet issuing";
      } else {
        combinedVerdict = "No — " + t.name + " is not a member, and " + h.name + " is " + STATUS_SHORT[h.status];
      }
      var targetPath = t.route_type
        ? "A practitioner would need a single-state license from the " + t.name + " licensing board."
        : "A practitioner should verify the " + t.name + " licensing board's independent application requirements for out-of-state practitioners.";
      return {
        type: "no",
        verdict: combinedVerdict,
        copy: h.name + " is " + STATUS_SHORT[h.status] + " under " + compact.name + ", while " + t.name + " is not a member. No compact " + unit + " connects these states. " + targetPath,
        note: "Compact rules do not apply in non-member states; confirm the target board's independent application requirements.",
        links: links.concat([compactLink])
      };
    }

    if (t.status === "not_member") {
      if (t.route_type) {
        var routeWord = t.route_type === "endorsement" ? " by endorsement" : "";
        return {
          type: "no",
          verdict: "No — " + t.name + " is not " + aShort + " state",
          copy: articleShortCap(compact) + " " + unit + " from " + h.name + " does not authorize practice in " + t.name + ". Apply to the " + t.name + " licensing board for a single-state license" + routeWord + "; the board's verified application page is linked on its record.",
          note: "Non-membership is not a ban on practice. It means the compact pathway does not apply; the target board controls state licensure.",
          links: links.concat([{ label: "Open " + t.name + " record", href: "/compacts/" + compact.slug + "/" + t.state_slug + "/" }])
        };
      }
      return {
        type: "no",
        verdict: "No — " + t.name + " is not " + aShort + " state",
        copy: articleShortCap(compact) + " " + unit + " from " + h.name + " does not authorize practice in " + t.name + ". Verify the " + t.name + " licensing board's independent application requirements for out-of-state practitioners before providing services.",
        note: "Non-membership is not a ban on practice. It means the compact pathway does not apply; confirm the state board's requirements before providing services.",
        links: links.concat([{ label: "Open " + t.name + " record", href: "/compacts/" + compact.slug + "/" + t.state_slug + "/" }])
      };
    }

    if (h.status !== "active") {
      var verdictHome, copyHome;
      if (h.status === "implementing") {
        if (compact.slug === "psypact") {
          verdictHome = "Not yet — " + h.name + " has enacted PSYPACT, but it is not yet effective";
          copyHome = h.name + " has enacted PSYPACT, but the law is not yet effective there. A " + h.name + " license cannot currently support a PSYPACT authorization, so practice in " + t.name + " under PSYPACT is not yet available.";
        } else if (compact.slug === "social-work") {
          verdictHome = "Not yet — " + h.name + " has enacted the Social Work Compact, but licenses are not yet being issued";
          copyHome = h.name + " is among the 35 states that have enacted the Social Work Compact, but no state is issuing multistate licenses yet. You cannot use a compact multistate license until implementation is complete.";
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
      return {
        type: h.status === "implementing" || h.status === "pending_legislation" ? "not-yet" : "no",
        verdict: verdictHome,
        copy: copyHome,
        note: "Enacted legislation and operational authority are different. Check the official state board or commission before relying on any compact pathway.",
        links: links.concat([compactLink])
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
      return {
        type: "not-yet",
        verdict: "Not yet — " + t.name + " has enacted " + compact.short_name + ", but is not yet issuing",
        copy: notYetCopy,
        note: "Keep the enacted status separate from active practice authority. Wait for the official commission or board to confirm that issuance has begun.",
        links: links.concat([compactLink])
      };
    }

    return {
      type: "not-yet",
      verdict: "Not yet — legislation is pending in " + t.name,
      copy: t.name + " has pending " + compact.short_name + " legislation and is not yet a member. Compact practice authority is not available in " + t.name + " at this time.",
      note: "Pending legislation can change; confirm the current status on the official commission site before applying.",
      links: links.concat([compactLink])
    };
  }

  function renderResult(container, result, compact, home, target) {
    container.setAttribute("data-result-type", result.type);
    var tagText = result.type === "yes"
      ? "Pathway available"
      : (result.type === "no"
        ? "No compact pathway"
        : (result.type === "same_state" ? "Same state selected" : "Not yet available"));
    var chips = '<div class="result-statuses">' +
      '<span class="result-status-chip"><b>' + esc(home.name) + '</b><span class="badge badge-' + esc(home.status) + '">' + esc(STATUS_WORD[home.status]) + '</span></span>' +
      '<span class="result-status-chip"><b>' + esc(target.name) + '</b><span class="badge badge-' + esc(target.status) + '">' + esc(STATUS_WORD[target.status]) + '</span></span>' +
      '</div>';
    var links = '<div class="result-links">' + result.links.map(function (l) {
      return '<a href="' + esc(l.href) + '">' + esc(l.label) + ' &rarr;</a>';
    }).join("") + '</div>';
    container.innerHTML =
      '<div class="result-top"><span class="result-tag res-' + esc(result.type) + '">' + esc(tagText) + '</span><span class="result-tag" style="margin-left:auto;text-transform:none;letter-spacing:0;font-weight:650;">' + esc(compact.short_name) + ' &middot; ' + esc(home.code) + ' &rarr; ' + esc(target.code) + '</span></div>' +
      '<p class="result-verdict">' + esc(result.verdict) + '</p>' +
      '<p class="result-copy">' + esc(result.copy) + '</p>' +
      chips +
      (result.note ? '<p class="result-note">' + esc(result.note) + '</p>' : '') +
      links;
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
    data.states.forEach(function (s) { stateByCode[s.code] = s; });

    var forms = document.querySelectorAll("[data-checker]");
    if (!forms.length) return;
    for (var i = 0; i < forms.length; i++) {
      setupForm(forms[i], compacts, records, stateByCode);
    }
    try { document.documentElement.setAttribute("data-checker-ready", "1"); } catch (err) { /* noop */ }
  }

  function setupForm(form, compacts, records, stateByCode) {
    var compactSel = form.querySelector("[data-checker-compact]");
    var homeSel = form.querySelector("[data-checker-home]");
    var targetSel = form.querySelector("[data-checker-target]");
    var resultBox = form.querySelector("[data-checker-result]");
    if (!compactSel || !homeSel || !targetSel || !resultBox) return;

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
        board_name: base.board_name || null,
        board_url: base.board_url || null,
        endorsement_url: base.endorsement_url || null
      };
    }

    function run(presetId) {
      var slug = compactSel.value;
      var homeCode = homeSel.value;
      var targetCode = targetSel.value;
      var compact = compacts[slug];
      var h = lookup(slug, homeCode);
      var t = lookup(slug, targetCode);
      if (!compact || !h || !t) {
        resultBox.setAttribute("data-result-type", "idle");
        resultBox.innerHTML = "<p class=\"result-copy\">Choose a compact, home state, and target state to see the pathway.</p>";
        return;
      }
      var result = buildResult(compact, h, t);
      renderResult(resultBox, result, compact, h, t);
      form.dataset.touched = "true";
      setPresetState(form, presetId || "");
    }

    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      run("");
    });
    [compactSel, homeSel, targetSel].forEach(function (sel) {
      sel.addEventListener("change", function () {
        if (form.dataset.touched === "true") run("");
      });
    });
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
        run(preset.id);
        resultBox.scrollIntoView({ block: "nearest" });
      });
    }

    // Partial deep-link support:
    //   ?compact=nlc
    //   ?compact=nlc&home=TX
    //   ?compact=nlc&target=CA   (home stays on the placeholder; never auto-select Texas)
    //   ?compact=nlc&home=TX&target=CA (runs automatically)
    try {
      var params = new URLSearchParams(window.location.search);
      var qpCompact = params.get("compact") || "";
      var qpHome = params.get("home") || "";
      var qpTarget = params.get("target") || "";
      var hasCompact = !!compacts[qpCompact];
      var hasHome = !!stateByCode[qpHome];
      var hasTarget = !!stateByCode[qpTarget];
      if (hasCompact) compactSel.value = qpCompact;
      homeSel.value = hasHome ? qpHome : "";
      targetSel.value = hasTarget ? qpTarget : "";
      if (hasCompact && hasHome && hasTarget) {
        run("");
      } else if (hasCompact && hasTarget && !hasHome) {
        resultBox.setAttribute("data-result-type", "idle");
        resultBox.innerHTML = '<div class="result-top"><span class="result-tag res-same_state">Choose your home state</span></div>' +
          '<p class="result-verdict">One more state needed</p>' +
          '<p class="result-copy">Compact and target state are prefilled. Select your home state (where you hold your license) to see the pathway.</p>';
      } else if (hasCompact) {
        resultBox.setAttribute("data-result-type", "idle");
        resultBox.innerHTML = '<p class="result-copy">Choose a home state and target state to see the pathway.</p>';
      }
    } catch (err) { /* no query support in this browser */ }
  }

  // Map + generic [data-href] keyboard/click navigation
  document.addEventListener("click", function (ev) {
    var target = ev.target && ev.target.closest ? ev.target.closest("[data-href]") : null;
    if (target) {
      var href = target.getAttribute("data-href");
      if (href) window.location.href = href;
    }
  });
  document.addEventListener("keydown", function (ev) {
    if (ev.key !== "Enter" && ev.key !== " ") return;
    var el = ev.target;
    if (el && el.getAttribute && el.getAttribute("data-href") && el.getAttribute("role") === "link") {
      ev.preventDefault();
      window.location.href = el.getAttribute("data-href");
    }
  });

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
          boxes[i].setAttribute("data-result-type", "idle");
          boxes[i].innerHTML = '<p class="result-copy">Interactive results are temporarily unavailable. Use the state-by-state tables on this page or open the <a href="/states/">state index</a>.</p>';
        }
      });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
