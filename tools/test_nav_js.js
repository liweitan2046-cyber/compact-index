/* Node behaviour harness for site/static/nav.js.
 * No dependencies: minimal fake DOM covering the mobile drawer focusout rules
 * and the generic [data-href] click/keyboard navigation guards. */
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ROOT = path.resolve(__dirname, "..");
const NAV_PATH = path.join(ROOT, "site", "static", "nav.js");
const NAV_CODE = fs.readFileSync(NAV_PATH, "utf8");

function matches(el, selector) {
  return String(selector).split(",").some((part) => {
    part = part.trim();
    if (!part) return false;
    if (part.startsWith(".")) return el.classList.contains(part.slice(1));
    if (part.startsWith("#")) return el.id === part.slice(1);
    if (part.startsWith("[") && part.endsWith("]")) {
      return Object.prototype.hasOwnProperty.call(el.attrs, part.slice(1, -1));
    }
    return el.tagName.toLowerCase() === part.toLowerCase();
  });
}

function makeEnv(opts) {
  opts = opts || {};
  const listeners = new Map();
  const timers = [];
  const window = {
    innerWidth: 390,
    opened: [],
    addEventListener(type, fn) {
      const key = "win:" + type;
      if (!listeners.has(key)) listeners.set(key, []);
      listeners.get(key).push(fn);
    },
    open(url, target, features) { window.opened.push([url, target, features]); },
    location: { href: "" },
  };
  const document = {
    activeElement: null,
    body: null,
    documentElement: null,
    listeners,
    addEventListener(type, fn) {
      const key = "doc:" + type;
      if (!listeners.has(key)) listeners.set(key, []);
      listeners.get(key).push(fn);
    },
    createElement(tag) { return new El(tag, document, window); },
    querySelector(sel) {
      if (sel === ".nav-toggle") return elements.toggle;
      return null;
    },
    getElementById(id) {
      if (id === "primary-nav") return elements.nav;
      return null;
    },
    querySelectorAll(sel) {
      return [];
    },
  };

  class El {
    constructor(tag, doc, win) {
      this.tagName = String(tag || "div").toUpperCase();
      this.document = doc;
      this.window = win;
      this.attrs = {};
      this.id = "";
      this.parent = null;
      this.children = [];
      this.hidden = false;
      this._listeners = new Map();
      const self = this;
      this.classList = {
        _set: new Set(),
        add(name) { this._set.add(name); },
        remove(name) { this._set.delete(name); },
        contains(name) { return this._set.has(name); },
        toggle(name, force) {
          const on = force === undefined ? !this._set.has(name) : !!force;
          if (on) this._set.add(name); else this._set.delete(name);
          return on;
        },
      };
      this._textNode = null;
    }
    set textContent(v) { this._text = String(v); }
    get textContent() { return this._text || ""; }
    setAttribute(k, v) { this.attrs[k] = String(v); if (k === "id") this.id = String(v); }
    getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; }
    appendChild(child) { child.parent = this; this.children.push(child); if (child.id) {} return child; }
    contains(node) {
      let cur = node;
      while (cur) {
        if (cur === this) return true;
        cur = cur.parent || null;
      }
      return false;
    }
    closest(selector) {
      let cur = this;
      while (cur) {
        if (matches(cur, selector)) return cur;
        cur = cur.parent || null;
      }
      return null;
    }
    addEventListener(type, fn) {
      if (!this._listeners.has(type)) this._listeners.set(type, []);
      this._listeners.get(type).push(fn);
    }
    dispatch(type, ev) {
      const fns = this._listeners.get(type) || [];
      fns.forEach((fn) => fn(ev || {}));
    }
    focus() { this.document.activeElement = this; }
    querySelector(sel) {
      if (this._query && this._query[sel]) return this._query[sel];
      return null;
    }
  }

  const elements = {};
  const root = new El("html", document, window);
  document.documentElement = root;
  document.body = new El("body", document, window);
  document.activeElement = document.body;
  root.classList.add("no-js");

  const wrap = opts.wrap === false ? null : new El("div", document, window);
  if (wrap) wrap.classList.add("nav-wrap");
  const toggle = new El("button", document, window);
  toggle.classList.add("nav-toggle");
  toggle.hidden = true;
  toggle.setAttribute("aria-expanded", "false");
  const toggleText = new El("span", document, window);
  toggleText.textContent = "Menu";
  toggle._query = { ".nav-toggle-text": toggleText };
  const nav = new El("nav", document, window);
  nav.id = "primary-nav";
  const firstLink = new El("a", document, window);
  firstLink.setAttribute("href", "/");
  const firstLinkText = new El("span", document, window);
  firstLink.appendChild(firstLinkText);
  nav.appendChild(firstLink);
  nav._query = { a: firstLink };
  if (wrap) { wrap.appendChild(toggle); wrap.appendChild(nav); }
  else { toggle.parent = null; nav.parent = null; }
  elements.toggle = toggle;
  elements.nav = nav;
  elements.wrap = wrap;
  elements.firstLink = firstLink;
  elements.root = root;
  elements.toggleText = toggleText;

  const sandbox = {
    window,
    document,
    setTimeout(fn) { timers.push(fn); return timers.length; },
    clearTimeout() {},
    console,
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(NAV_CODE, sandbox, { filename: "nav.js" });
  return {
    window, document, elements, root,
    flush() {
      while (timers.length) timers.shift()();
    },
    docDispatch(type, ev) {
      (listeners.get("doc:" + type) || []).forEach((fn) => fn(ev));
    },
    winDispatch(type, ev) {
      (listeners.get("win:" + type) || []).forEach((fn) => fn(ev));
    },
  };
}

const results = [];
let failed = 0;
function add(id, name, pass, detail) {
  results.push({ id, name, pass: !!pass, detail: detail || "" });
  if (!pass) failed++;
}

function clickEvent(target, extra) {
  const ev = Object.assign({
    target,
    button: 0,
    defaultPrevented: false,
    metaKey: false,
    ctrlKey: false,
    shiftKey: false,
    prevented: false,
    preventDefault() { this.prevented = true; },
  }, extra || {});
  return ev;
}

// N01: drawer opens via toggle click (focus moves to first nav link).
(function testN01() {
  const env = makeEnv();
  const { toggle, nav, firstLink } = env.elements;
  toggle.dispatch("click", { target: toggle });
  add("N01", "toggle_click_opens_drawer_and_focuses_link",
    toggle.getAttribute("aria-expanded") === "true" &&
    nav.classList.contains("is-open") &&
    env.document.activeElement === firstLink,
    "expanded=" + toggle.getAttribute("aria-expanded"));
})();

// N02: focusout while focus falls back to document.body keeps the drawer open.
(function testN02() {
  const env = makeEnv();
  const { toggle, nav, wrap } = env.elements;
  toggle.dispatch("click", { target: toggle });
  env.document.activeElement = env.document.body;
  wrap.dispatch("focusout", { target: nav });
  env.flush();
  add("N02", "focusout_to_body_keeps_drawer_open",
    toggle.getAttribute("aria-expanded") === "true" && nav.classList.contains("is-open"),
    "expanded=" + toggle.getAttribute("aria-expanded"));
})();

// N03: focusout with real focus outside nav/toggle closes the drawer.
(function testN03() {
  const env = makeEnv();
  const { toggle, nav, wrap } = env.elements;
  toggle.dispatch("click", { target: toggle });
  const outside = env.document.createElement("button");
  env.document.body.appendChild(outside);
  outside.focus();
  wrap.dispatch("focusout", { target: toggle });
  env.flush();
  add("N03", "focusout_to_outside_element_closes_drawer",
    toggle.getAttribute("aria-expanded") === "false" && !nav.classList.contains("is-open"),
    "expanded=" + toggle.getAttribute("aria-expanded"));
})();

// N04: focusout listener is bound to .nav-wrap; fallback binds nav and toggle.
(function testN04() {
  const env = makeEnv();
  const envNoWrap = makeEnv({ wrap: false });
  const navSrc = NAV_CODE;
  const noWrapClosed = (function () {
    const { toggle, nav } = envNoWrap.elements;
    toggle.dispatch("click", { target: toggle });
    const outside = envNoWrap.document.createElement("button");
    outside.focus();
    nav.dispatch("focusout", { target: nav });
    envNoWrap.flush();
    return toggle.getAttribute("aria-expanded") === "false";
  })();
  add("N04", "focusout_bound_to_nav_wrap_with_nav_toggle_fallback",
    env.elements.wrap !== null && navSrc.indexOf('closest(".nav-wrap")') !== -1 &&
    navSrc.indexOf("navWrap.addEventListener(\"focusout\"") !== -1 && noWrapClosed,
    "fallbackClosed=" + noWrapClosed);
})();

// N05: nested interactive elements inside [data-href] do not trigger outer navigation.
(function testN05() {
  const env = makeEnv();
  const box = env.document.createElement("div");
  box.setAttribute("data-href", "/target/");
  const anchor = env.document.createElement("a");
  anchor.setAttribute("href", "/inner/");
  const button = env.document.createElement("button");
  box.appendChild(anchor);
  box.appendChild(button);
  let prevented = 0;
  env.docDispatch("click", clickEvent(anchor, { preventDefault() { prevented++; } }));
  env.docDispatch("click", clickEvent(button, { preventDefault() { prevented++; } }));
  const afterNested = env.window.location.href;
  env.docDispatch("click", clickEvent(box, { preventDefault() { prevented++; } }));
  add("N05", "data_href_nested_anchor_and_button_do_not_navigate",
    afterNested === "" && env.window.location.href === "/target/",
    "nestedHref=" + JSON.stringify(afterNested) + " outer=" + env.window.location.href);
})();

// N06: ctrl/meta click opens a new tab with noopener.
(function testN06() {
  const env = makeEnv();
  const box = env.document.createElement("div");
  box.setAttribute("data-href", "/multi/");
  env.docDispatch("click", clickEvent(box, { ctrlKey: true }));
  env.docDispatch("click", clickEvent(box, { metaKey: true }));
  const opened = env.window.opened;
  add("N06", "data_href_ctrl_and_meta_click_open_blank_noopener",
    opened.length === 2 &&
    opened.every((o) => o[0] === "/multi/" && o[1] === "_blank" && o[2] === "noopener") &&
    env.window.location.href === "",
    JSON.stringify(opened));
})();

// N07: role=link responds to Enter only (not Space).
(function testN07() {
  const env = makeEnv();
  const link = env.document.createElement("div");
  link.setAttribute("data-href", "/kb/");
  link.setAttribute("role", "link");
  link.setAttribute("tabindex", "0");
  const spaceEv = { key: " ", target: link, preventDefault() {} };
  env.docDispatch("keydown", spaceEv);
  const afterSpace = env.window.location.href;
  const enterEv = { key: "Enter", target: link, preventDefault() {} };
  env.docDispatch("keydown", enterEv);
  const afterEnter = env.window.location.href;
  add("N07", "role_link_enter_navigates_and_space_is_ignored",
    afterSpace === "" && afterEnter === "/kb/",
    "space=" + JSON.stringify(afterSpace) + " enter=" + JSON.stringify(afterEnter));
})();

// N08: protocol-relative and non-path hrefs are rejected for click and keyboard.
(function testN08() {
  const env = makeEnv();
  const evil = env.document.createElement("div");
  evil.setAttribute("data-href", "//evil.example/x");
  evil.setAttribute("role", "link");
  env.docDispatch("click", clickEvent(evil));
  env.docDispatch("keydown", { key: "Enter", target: evil, preventDefault() {} });
  const afterEvil = env.window.location.href;
  const rel = env.document.createElement("div");
  rel.setAttribute("data-href", "relative/path");
  env.docDispatch("click", clickEvent(rel));
  add("N08", "unsafe_data_href_values_are_rejected",
    afterEvil === "" && env.window.location.href === "" && env.window.opened.length === 0,
    "href=" + JSON.stringify(afterEvil));
})();

console.log(JSON.stringify({ total: results.length, failed, results }, null, 2));
process.exit(failed ? 1 : 0);
