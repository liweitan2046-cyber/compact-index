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

  window.addEventListener("resize", function () {
    if (window.innerWidth > 900 && isOpen()) setOpen(false, false);
  });
})();
