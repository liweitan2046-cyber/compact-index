/* Compact Index — progressive enhancement for table filters and page TOC. */
(function () {
  "use strict";
  var doc = document;
  function all(sel, root) { return Array.prototype.slice.call((root || doc).querySelectorAll(sel)); }
  function attr(el, name) { return el && el.getAttribute ? (el.getAttribute(name) || "") : ""; }
  function norm(s) { return String(s || "").toLowerCase(); }
  function setPressed(btn, on) {
    if (!btn) return;
    btn.classList.toggle("is-active", on);
    btn.setAttribute("aria-pressed", on ? "true" : "false");
  }
  function groupEl(root, name) { return root.querySelector('[data-chip-group="' + name + '"]'); }
  function chipValue(root, name) {
    var g = groupEl(root, name);
    var active = g ? g.querySelector(".filter-chip.is-active") : null;
    return active ? (attr(active, "data-value") || "all") : "all";
  }
  function readQuery(root) {
    var input = root.querySelector('[data-filter="search"]');
    return input ? norm(input.value).replace(/^\s+|\s+$/g, "") : "";
  }
  function matchText(el, q) { return !q || norm(el.textContent).indexOf(q) !== -1; }
  function matchState(row, q) {
    if (!q) return true;
    var code = norm(attr(row, "data-code"));
    if (q.length === 2) return code === q || norm(attr(row, "data-state")).indexOf(q) === 0;
    return norm(attr(row, "data-state")).indexOf(q) !== -1 || code.indexOf(q) !== -1;
  }
  function updateCount(root, text, empty) {
    var count = root.querySelector("[data-filter-count]");
    if (count) count.textContent = text;
    var box = root.querySelector("[data-filter-empty]");
    if (box) box.hidden = !empty;
  }
  function targetTable(root, fallback) {
    return doc.querySelector(attr(root, "data-target") || fallback);
  }

  function applyStates(root) {
    var table = targetTable(root, "#states-table");
    if (!table) return;
    var tbody = table.querySelector("tbody");
    if (!tbody) return;
    var rows = all("tr", tbody);
    var q = readQuery(root);
    var region = chipValue(root, "region");
    var compactSel = root.querySelector('[data-filter="compact"]');
    var compact = compactSel ? compactSel.value : "all";
    var sortSel = root.querySelector('[data-filter="sort"]');
    var sort = sortSel ? sortSel.value : "az";
    var list = rows.slice();
    list.sort(function (a, b) {
      if (sort === "active_desc" || sort === "active_asc") {
        var av = parseInt(attr(a, "data-active-count"), 10) || 0;
        var bv = parseInt(attr(b, "data-active-count"), 10) || 0;
        if (av !== bv) return sort === "active_desc" ? bv - av : av - bv;
      }
      return attr(a, "data-state").localeCompare(attr(b, "data-state"));
    });
    var sameOrder = list.length === rows.length && list.every(function (row, i) { return row === rows[i]; });
    if (!sameOrder) list.forEach(function (row) { tbody.appendChild(row); });
    var visible = 0;
    list.forEach(function (row) {
      var okQ = matchState(row, q);
      var okRegion = region === "all" || attr(row, "data-region") === region;
      var compacts = attr(row, "data-compacts").split(",");
      var okCompact = compact === "all" || compacts.indexOf(compact) !== -1;
      var show = okQ && okRegion && okCompact;
      row.hidden = !show;
      if (show) visible += 1;
    });
    updateCount(root, "Showing " + visible + " of " + rows.length + " jurisdictions", visible === 0);
  }

  var STATUS_ORDER = ["active", "implementing", "pending_legislation", "not_member"];
  function applyCompact(root) {
    var table = targetTable(root, "#jurisdictions-table");
    if (!table) return;
    var tbody = table.querySelector("tbody");
    if (!tbody) return;
    var rows = all("tr", tbody);
    var q = readQuery(root);
    var status = chipValue(root, "status");
    var sortSel = root.querySelector('[data-filter="sort"]');
    var sort = sortSel ? sortSel.value : "az";
    var list = rows.slice();
    list.sort(function (a, b) {
      if (sort === "status") {
        var ai = STATUS_ORDER.indexOf(attr(a, "data-status"));
        var bi = STATUS_ORDER.indexOf(attr(b, "data-status"));
        if (ai !== bi) return ai - bi;
      }
      return attr(a, "data-state").localeCompare(attr(b, "data-state"));
    });
    var sameOrder = list.length === rows.length && list.every(function (row, i) { return row === rows[i]; });
    if (!sameOrder) list.forEach(function (row) { tbody.appendChild(row); });
    var visible = 0;
    list.forEach(function (row) {
      var okQ = matchState(row, q);
      var okStatus = status === "all" || attr(row, "data-status") === status;
      var show = okQ && okStatus;
      row.hidden = !show;
      if (show) visible += 1;
    });
    updateCount(root, "Showing " + visible + " of " + rows.length + " jurisdictions", visible === 0);
  }

  function applyPricing(root) {
    var table = targetTable(root, "#included-routes-table");
    if (!table) return;
    var rows = all("tbody tr", table);
    var q = readQuery(root);
    var state = chipValue(root, "state");
    var kind = chipValue(root, "kind");
    var visible = 0;
    rows.forEach(function (row) {
      var okState = state === "all" || attr(row, "data-route-state") === state;
      var okKind = kind === "all" || attr(row, "data-route-kind") === kind;
      var show = okState && okKind && matchText(row, q);
      row.hidden = !show;
      if (show) visible += 1;
    });
    updateCount(root, "Showing " + visible + " of " + rows.length + " routes", visible === 0);
  }

  function applyChanges(root) {
    var cards = all(".timeline-item[data-change-group]");
    var q = readQuery(root);
    var compact = chipValue(root, "compact");
    var group = chipValue(root, "group");
    var visible = 0;
    cards.forEach(function (card) {
      var okCompact = compact === "all" || attr(card, "data-compact") === compact;
      var okGroup = group === "all" || attr(card, "data-change-group") === group;
      var show = okCompact && okGroup && matchText(card, q);
      card.hidden = !show;
      if (show) visible += 1;
    });
    var filtered = compact !== "all" || group !== "all" || !!q;
    all("[data-change-section]", doc).forEach(function (section) {
      var name = attr(section, "data-change-section");
      if (group !== "all" && group !== name) { section.hidden = true; return; }
      var secCards = all(".timeline-item", section);
      var any = secCards.some(function (card) { return !card.hidden; });
      section.hidden = filtered && secCards.length > 0 && !any;
    });
    updateCount(root, "Showing " + visible + " of " + cards.length + " changes", visible === 0);
  }

  function applyDataset(root) {
    var rows = [];
    all("[data-field-table]", doc).forEach(function (table) {
      rows = rows.concat(all("tbody tr", table));
    });
    var q = readQuery(root);
    var visible = 0;
    rows.forEach(function (row) {
      var show = matchText(row, q);
      row.hidden = !show;
      if (show) visible += 1;
    });
    updateCount(root, "Showing " + visible + " of " + rows.length + " fields", visible === 0);
  }

  var APPLY = { states: applyStates, compact: applyCompact, pricing: applyPricing, changes: applyChanges, dataset: applyDataset };

  function resetRoot(root) {
    var input = root.querySelector('[data-filter="search"]');
    if (input) input.value = "";
    all("[data-chip-group]", root).forEach(function (group) {
      all(".filter-chip", group).forEach(function (btn) {
        setPressed(btn, attr(btn, "data-value") === "all");
      });
    });
    all("select[data-filter]", root).forEach(function (sel) {
      sel.selectedIndex = 0;
      sel.value = sel.options && sel.options[0] ? sel.options[0].value : "all";
    });
  }

  function initFilters() {
    all("[data-explore]").forEach(function (root) {
      var kind = attr(root, "data-explore");
      var apply = APPLY[kind];
      if (!apply) return;
      root.addEventListener("click", function (ev) {
        var target = ev.target;
        if (!target || !target.closest) return;
        var chip = target.closest(".filter-chip");
        if (chip && root.contains(chip)) {
          var group = chip.parentNode;
          all(".filter-chip", group).forEach(function (btn) { setPressed(btn, btn === chip); });
          apply(root);
          return;
        }
        if (target.closest("[data-reset]")) {
          resetRoot(root);
          apply(root);
        }
      });
      root.addEventListener("input", function (ev) {
        if (ev.target && attr(ev.target, "data-filter") === "search") apply(root);
      });
      root.addEventListener("change", function (ev) {
        if (ev.target && ev.target.tagName === "SELECT") apply(root);
      });
      apply(root);
    });
  }

  function initToc() {
    var links = all('.page-toc a[href^="#"], .page-toc-mobile a[href^="#"], .page-jump-bar a[href^="#"]');
    if (!links.length) return;
    var map = {};
    var targets = [];
    links.forEach(function (link) {
      var id = (link.getAttribute("href") || "").slice(1);
      if (!id) return;
      if (!map[id]) {
        var el = doc.getElementById(id);
        if (!el) return;
        map[id] = { id: id, el: el, links: [] };
        targets.push(map[id]);
      }
      map[id].links.push(link);
    });
    if (!targets.length) return;
    var current = "";
    function setActive(id) {
      if (id === current) return;
      current = id;
      targets.forEach(function (t) {
        var on = t.id === id;
        t.links.forEach(function (link) {
          link.classList.toggle("is-active", on);
          if (on) link.setAttribute("aria-current", "location");
          else link.removeAttribute("aria-current");
        });
      });
    }
    var ticking = false;
    function update() {
      ticking = false;
      var offset = 150;
      var visible = targets.filter(function (t) { return !t.el.hidden; });
      if (!visible.length) return;
      var active = visible[0].id;
      for (var i = 0; i < visible.length; i += 1) {
        if (visible[i].el.getBoundingClientRect().top <= offset) active = visible[i].id;
        else break;
      }
      var root = doc.documentElement;
      if (window.pageYOffset + window.innerHeight >= root.scrollHeight - 4) active = visible[visible.length - 1].id;
      setActive(active);
    }
    function request() {
      if (ticking) return;
      ticking = true;
      if (window.requestAnimationFrame) window.requestAnimationFrame(update);
      else setTimeout(update, 80);
    }
    window.addEventListener("scroll", request, { passive: true });
    window.addEventListener("resize", request);
    window.addEventListener("hashchange", request);
    all(".page-toc-mobile a, .page-jump-bar a").forEach(function (link) {
      link.addEventListener("click", function () {
        var det = link.closest ? link.closest("details") : null;
        if (det) det.open = false;
        var id = (link.getAttribute("href") || "").slice(1);
        if (id && map[id]) setActive(id);
      });
    });
    update();
  }

  initFilters();
  initToc();
})();
