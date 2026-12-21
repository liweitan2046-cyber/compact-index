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
      while (box.firstChild) box.removeChild(box.firstChild);
      box.classList.add("is-loaded");
      box.appendChild(frame);
    });
  });
})();
