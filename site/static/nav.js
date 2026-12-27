/* Compact Index — responsive primary navigation (menu toggle, Escape, focus return) */
(function () {
  "use strict";

  var root = document.documentElement;
  root.classList.remove("no-js");
  root.classList.add("has-js");

  var toggle = document.querySelector(".nav-toggle");
  var nav = document.getElementById("primary-nav");
  if (!toggle || !nav) return;

  // Without JS the links stay visible; with JS the compact toggle takes over.
  toggle.hidden = false;

  function isOpen() {
    return toggle.getAttribute("aria-expanded") === "true";
  }

  function setOpen(open, restoreFocus) {
    toggle.setAttribute("aria-expanded", open ? "true" : "false");
    toggle.setAttribute("aria-label", open ? "Close menu" : "Open menu");
    toggle.classList.toggle("is-active", open);
    nav.classList.toggle("is-open", open);
    var text = toggle.querySelector(".nav-toggle-text");
    if (text) text.textContent = open ? "Close" : "Menu";
    if (open) {
      var first = nav.querySelector("a");
      if (first) first.focus();
    } else if (restoreFocus) {
      toggle.focus();
    }
  }

  toggle.addEventListener("click", function () {
    setOpen(!isOpen(), true);
  });

  document.addEventListener("keydown", function (ev) {
    if ((ev.key === "Escape" || ev.key === "Esc") && isOpen()) {
      ev.preventDefault();
      setOpen(false, true);
    }
  });

  document.addEventListener("click", function (ev) {
    if (!isOpen()) return;
    if (nav.contains(ev.target) || toggle.contains(ev.target)) return;
    setOpen(false, false);
  });

  nav.addEventListener("click", function (ev) {
    if (ev.target && ev.target.closest && ev.target.closest("a") && isOpen()) {
      setOpen(false, false);
    }
  });

  function onFocusOut() {
    if (!isOpen()) return;
    // Defer so focus moving inside the nav (tabbing between links) is not
    // mistaken for leaving; only close once focus is truly outside header+nav.
    setTimeout(function () {
      if (!isOpen()) return;
      var active = document.activeElement;
      if (!active || active === document.body || active === document.documentElement) return;
      if (nav.contains(active) || toggle.contains(active)) return;
      setOpen(false, false);
    }, 0);
  }

  // Bind to the shared .nav-wrap (toggle + nav) so keyboard focus moves between
  // the toggle and nav links (including Shift+Tab) are still observed; without
  // a .nav-wrap fall back to both controls. A focusout leaving only body (blank
  // padding inside the drawer or a scrollbar drag) must not close the drawer.
  var navWrap = nav.closest ? nav.closest(".nav-wrap") : null;
  if (navWrap) {
    navWrap.addEventListener("focusout", onFocusOut);
  } else {
    nav.addEventListener("focusout", onFocusOut);
    toggle.addEventListener("focusout", onFocusOut);
  }

  window.addEventListener("resize", function () {
    if (window.innerWidth > 900 && isOpen()) setOpen(false, false);
  });
})();

/* Map + generic [data-href] keyboard/click navigation.
   Moved out of checker.js so lightweight pages (e.g. /compacts/<slug>/) keep
   the interactive U.S. map without loading the full checker bundle. */
(function () {
  "use strict";
  var SAFE_PATH = /^\/(?!\/)/;
  function safeHref(raw) {
    if (typeof raw !== "string") return null;
    return SAFE_PATH.test(raw) ? raw : null;
  }
  document.addEventListener("click", function (ev) {
    if (ev.defaultPrevented) return;
    if (ev.button !== 0) return;
    var target = ev.target && ev.target.closest ? ev.target.closest("[data-href]") : null;
    if (!target) return;
    // Nested interactive controls inside a [data-href] container keep their own
    // click behavior instead of triggering the outer navigation.
    var interactive = ev.target && ev.target.closest
      ? ev.target.closest("a, button, input, select, textarea, summary")
      : null;
    if (interactive && interactive !== target && target.contains(interactive)) return;
    var href = safeHref(target.getAttribute("data-href"));
    if (!href) return;
    if (ev.metaKey || ev.ctrlKey || ev.shiftKey) {
      ev.preventDefault();
      window.open(href, "_blank", "noopener");
      return;
    }
    window.location.href = href;
  });
  document.addEventListener("keydown", function (ev) {
    if (ev.key !== "Enter") return;
    var el = ev.target;
    if (el && el.getAttribute && el.getAttribute("data-href") && el.getAttribute("role") === "link") {
      var href = safeHref(el.getAttribute("data-href"));
      if (!href) return;
      ev.preventDefault();
      if (ev.metaKey || ev.ctrlKey || ev.shiftKey) {
        window.open(href, "_blank", "noopener");
        return;
      }
      window.location.href = href;
    }
  });
})();

/* Click-to-load video placeholder: mounts the YouTube iframe only after an
   explicit user click (no third-party request on page load). */
(function () {
  "use strict";
  var EMBED_PREFIX = "https://www.youtube-nocookie.com/embed/";
  var buttons = document.querySelectorAll("[data-video-load]");
  if (!buttons.length) return;
  Array.prototype.forEach.call(buttons, function (btn) {
    btn.addEventListener("click", function () {
      var src = btn.getAttribute("data-embed-src") || "";
      if (src.indexOf(EMBED_PREFIX) !== 0) return;
      var box = btn.closest ? btn.closest(".video-embed") : null;
      if (!box) return;
      var title = btn.getAttribute("data-video-title") || "Video";
      var frame = document.createElement("iframe");
      frame.setAttribute("src", src);
      frame.setAttribute("title", title);
      frame.setAttribute("allowfullscreen", "");
      frame.setAttribute("referrerpolicy", "strict-origin-when-cross-origin");
      frame.className = "video-frame";
      frame.setAttribute("tabindex", "-1");
      while (box.firstChild) box.removeChild(box.firstChild);
      box.classList.add("is-loaded");
      box.appendChild(frame);
      try { frame.focus(); } catch (e) { /* ignore */ }
    });
  });
})();
