#!/usr/bin/env python3
"""M1.3 screenshot, layout-metrics and browser-audit capture.

Produces
--------
* ``docs/M1.3/screenshots/*.png`` - the 17 M1.3 deliverable screenshots.
  ``before-*`` come from a clean export of commit ``d384f19`` built into
  ``.tmp/m13-before-dist``; ``after-*`` come from the current working tree
  built into ``site/dist`` (jobs mode ``off``) and ``.tmp/m13-preview/live``.
* ``docs/M1.3/M1.3-Layout-Metrics.json`` - getBoundingClientRect() numbers
  for every viewport (before vs after), the six directory bars, page widths,
  scroll widths and key mobile element heights.
* ``.tmp/m13-browser-audit.json`` - raw browser interaction audit (checker
  deep links / presets / inline results / profession hint sync, mobile menu
  keyboard + touch, 200% zoom, font-size preference, scroll / wheel / touch /
  select, overflow matrix, live jobs scenarios: live, no-JS, off, sample,
  expired, API error, close-and-refresh, rollback).

Usage::

    python -B -X utf8 tools/capture_m13.py

The browser is headless Chrome driven over CDP (same helper classes as the M1
capture scripts). Nothing is mocked inside the page: jobs come from the real
``tools.serve_m13`` same-origin server backed by ``data/jobs`` and the M5.1.1
read-time public API.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))

from capture_screenshots import CDP, ChromeSession  # noqa: E402
from capture_m1_screenshots import (  # noqa: E402
    OVERFLOW_JS,
    clip_shot,
    full_shot,
    goto,
    shot_png,
    wait,
)
from tools import serve_m13  # noqa: E402
from tools.jobs import config as jobs_config, models as jobs_models, publish as jobs_publish, store as jobs_store  # noqa: E402

DOCS = ROOT / "docs" / "M1.3"
SHOTS = DOCS / "screenshots"
DEFAULT_DIST = ROOT / "site" / "dist"
PREVIEW = ROOT / ".tmp" / "m13-preview"
BEFORE_SRC = ROOT / ".tmp" / "m13-before-src"
BEFORE_DIST = ROOT / ".tmp" / "m13-before-dist"
EXPIRED_DATA = ROOT / ".tmp" / "m13-expired-data"
CLOSE_DATA = ROOT / ".tmp" / "m13-close-data"
DATA_DIR = ROOT / "data" / "jobs"
METRICS_OUT = DOCS / "M1.3-Layout-Metrics.json"
AUDIT_OUT = ROOT / ".tmp" / "m13-browser-audit.json"
CDP_PORT = int(os.environ.get("COMPACT_M13_CDP_PORT", "9343"))
BASELINE_COMMIT = "d384f19"

VIEWPORTS = {
    "desktop": {"width": 1440, "height": 900, "device_scale_factor": 1, "mobile": False},
    "laptop": {"width": 1280, "height": 800, "device_scale_factor": 1, "mobile": False},
    "tablet": {"width": 768, "height": 1024, "device_scale_factor": 1, "mobile": True},
    "mobile": {"width": 390, "height": 844, "device_scale_factor": 2, "mobile": True},
    "mobile-small": {"width": 360, "height": 800, "device_scale_factor": 2, "mobile": True},
    "small-320": {"width": 320, "height": 700, "device_scale_factor": 2, "mobile": True},
}

PAGES = [
    "/",
    "/tools/checker/",
    "/tools/checker/?compact=nlc&home=TX&target=CA",
    "/compacts/nlc/",
    "/compacts/social-work/",
    "/states/california/",
    "/changes/",
    "/guides/california-rn-endorsement/",
    "/pricing/",
    "/terms/",
]


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_site(dist: Path, mode: str | None = None, data_dir: Path | None = None, src: Path = ROOT) -> str:
    env = dict(os.environ)
    env["COMPACT_DIST_DIR"] = str(dist)
    env["PYTHONUTF8"] = "1"
    if mode is not None:
        env["COMPACT_JOBS_MODE"] = mode
    else:
        env.pop("COMPACT_JOBS_MODE", None)
    if data_dir is not None:
        env["COMPACT_JOBS_DATA_DIR"] = str(data_dir)
    else:
        env.pop("COMPACT_JOBS_DATA_DIR", None)
    proc = subprocess.run(
        [sys.executable, "-B", str(src / "site" / "build.py")],
        cwd=str(src),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"build failed ({src}, {mode}):\n{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}")
    return proc.stdout


ARCHIVE = ROOT / ".tmp" / "m13-build-archive"


def fresh_build(dist: Path, mode: str | None = None, data_dir: Path | None = None, src: Path = ROOT) -> str:
    """Build into ``dist`` without a bulk delete: archive any existing dir by rename."""
    if dist.exists():
        ARCHIVE.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        target = ARCHIVE / f"{dist.parent.name}-{dist.name}-{stamp}"
        n = 1
        while target.exists():
            n += 1
            target = ARCHIVE / f"{dist.parent.name}-{dist.name}-{stamp}-{n}"
        os.rename(dist, target)
    return build_site(dist, mode=mode, data_dir=data_dir, src=src)


def ensure_before() -> None:
    if (BEFORE_DIST / "index.html").is_file():
        return
    if not (BEFORE_SRC / "site" / "build.py").is_file():
        BEFORE_SRC.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(["git", "archive", BASELINE_COMMIT], cwd=str(ROOT), capture_output=True)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.decode("utf-8", "replace"))
        import io
        import tarfile

        with tarfile.open(fileobj=io.BytesIO(proc.stdout)) as tf:
            tf.extractall(BEFORE_SRC)
    build_site(BEFORE_DIST, src=BEFORE_SRC)


def ensure_after() -> None:
    fresh_build(DEFAULT_DIST, mode="off")
    fresh_build(PREVIEW / "live", mode="live", data_dir=DATA_DIR)
    fresh_build(PREVIEW / "sample", mode="sample", data_dir=DATA_DIR)


def start_srv(dist: Path, data_dir: Path | None = None, fixed_now=None, default_mode: str = "normal"):
    srv, th, base = serve_m13.start_server(dist, data_dir=data_dir, fixed_now=fixed_now, default_mode=default_mode)
    srv.handle_error = lambda *a, **k: None  # Chrome closes keep-alive sockets abruptly
    return srv, th, base


def stop_srv(srv) -> None:
    try:
        srv.shutdown()
    except Exception:
        pass
    try:
        srv.server_close()
    except Exception:
        pass


def clip_selector(cdp: CDP, path: Path, selector: str, pad_top: float = 24, pad_bottom: float = 24):
    info = json.loads(
        cdp.evaluate(
            "(() => { const el = document.querySelector(%s); if (!el) return 'null';"
            " const r = el.getBoundingClientRect();"
            " return JSON.stringify({top: r.top + window.scrollY, height: r.height}); })()" % json.dumps(selector)
        )
    )
    if not info:
        return None
    return clip_shot(cdp, path, info["top"] - pad_top, info["height"] + pad_top + pad_bottom)


MEASURE_JS = r"""
(() => {
  const R = n => Math.round(n * 100) / 100;
  const rect = el => { if (!el) return null; const r = el.getBoundingClientRect();
    return {top: R(r.top), bottom: R(r.bottom), left: R(r.left), right: R(r.right), width: R(r.width), height: R(r.height),
            doc_top: R(r.top + window.scrollY), doc_bottom: R(r.bottom + window.scrollY)}; };
  const q = s => document.querySelector(s);
  const qa = s => Array.from(document.querySelectorAll(s));
  const txt = el => el ? (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim() : null;
  const doc = document.documentElement;
  const vw = window.innerWidth, vh = window.innerHeight;

  // ---- headline line structure ----
  const h1 = q('h1');
  let h1Info = null;
  if (h1) {
    const cs = getComputedStyle(h1);
    const walker = document.createTreeWalker(h1, NodeFilter.SHOW_TEXT);
    const words = [];
    let node;
    while ((node = walker.nextNode())) {
      const t = node.textContent, re = /\S+/g, m = re.exec(t);
      let mm;
      while ((mm = re.exec(t))) {
        const r = document.createRange();
        r.setStart(node, mm.index); r.setEnd(node, mm.index + mm[0].length);
        const b = r.getBoundingClientRect();
        if (b.width > 0 || b.height > 0) words.push({w: mm[0], top: R(b.top)});
      }
      void m;
    }
    const tops = [];
    words.forEach(x => { if (!tops.some(t => Math.abs(t - x.top) <= 3)) tops.push(x.top); });
    tops.sort((a, b) => a - b);
    const lastTop = tops.length ? tops[tops.length - 1] : null;
    h1Info = {
      text: txt(h1), rect: rect(h1), fontSize: cs.fontSize, lineHeight: cs.lineHeight, fontWeight: cs.fontWeight,
      lines: tops.length, lastLineWords: lastTop === null ? 0 : words.filter(x => Math.abs(x.top - lastTop) <= 3).length,
      textWrap: cs.textWrap || cs.textWrapStyle || ''
    };
  }

  // ---- header / hero ----
  const hero = q('.home-hero');
  const header = q('.site-header');
  const navToggle = q('.nav-toggle');
  const nav = q('#primary-nav');
  const heroInfo = {
    hero: rect(hero),
    paddingTop: hero ? getComputedStyle(hero).paddingTop : null,
    paddingBottom: hero ? getComputedStyle(hero).paddingBottom : null,
    copy: rect(q('.home-hero-copy')),
    card: rect(q('.home-checker') || q('.checker-card')),
    meta: rect(q('.home-hero-meta')),
    kicker: q('.home-kicker') ? {rect: rect(q('.home-kicker')), text: txt(q('.home-kicker'))} : null,
    lede: q('.home-lede') ? {rect: rect(q('.home-lede')), text: txt(q('.home-lede')), fontSize: getComputedStyle(q('.home-lede')).fontSize} : null,
    trust: q('.home-trust') ? {rect: rect(q('.home-trust')), text: txt(q('.home-trust'))} : null,
    proof: q('.home-proof') ? {rect: rect(q('.home-proof')), text: txt(q('.home-proof'))} : null,
    topline: rect(q('.topline')), toplineText: txt(q('.topline')),
    header: rect(header),
    brand: rect(q('.brand')),
    navToggle: navToggle ? {rect: rect(navToggle), display: getComputedStyle(navToggle).display, hiddenAttr: navToggle.hasAttribute('hidden'), expanded: navToggle.getAttribute('aria-expanded')} : null,
    nav: nav ? {display: getComputedStyle(nav).display, rect: rect(nav)} : null
  };

  // ---- checker form ----
  const form = q('[data-checker]');
  const compactSel = form ? form.querySelector('[data-checker-compact]') : null;
  const homeSel = form ? form.querySelector('[data-checker-home]') : null;
  const targetSel = form ? form.querySelector('[data-checker-target]') : null;
  const btn = form ? form.querySelector('button[type="submit"]') : null;
  const result = (form && form.querySelector('[data-checker-result]')) || q('[data-checker-result]');
  const hint = q('[data-checker-hint]');
  const homeHint = q('[data-checker-home-hint]');
  const note = q('.form-note');
  const homeR = rect(homeSel), targetR = rect(targetSel);
  const checkerInfo = {
    form: rect(form),
    cardHead: rect(q('.checker-card-head')),
    cardTitle: q('.home-checker h2') ? {rect: rect(q('.home-checker h2')), text: txt(q('.home-checker h2')), fontSize: getComputedStyle(q('.home-checker h2')).fontSize} : null,
    compact: {rect: rect(compactSel), value: compactSel ? compactSel.value : null, options: compactSel ? compactSel.options.length : 0},
    home: {rect: homeR, value: homeSel ? homeSel.value : null, options: homeSel ? homeSel.options.length : 0},
    target: {rect: targetR, value: targetSel ? targetSel.value : null, options: targetSel ? targetSel.options.length : 0},
    home_target: {
      top_diff: homeR && targetR ? R(Math.abs(homeR.top - targetR.top)) : null,
      bottom_diff: homeR && targetR ? R(Math.abs(homeR.bottom - targetR.bottom)) : null,
      height_diff: homeR && targetR ? R(Math.abs(homeR.height - targetR.height)) : null
    },
    labels: form ? Array.from(form.querySelectorAll('.field-row label')).map(l => ({text: txt(l), rect: rect(l), fontSize: getComputedStyle(l).fontSize})) : [],
    fieldRow: rect(q('.field-row')),
    button: btn ? {rect: rect(btn), text: txt(btn), fontSize: getComputedStyle(btn).fontSize} : null,
    formNote: note ? {rect: rect(note), text: txt(note), fontSize: getComputedStyle(note).fontSize} : null,
    hint: hint ? {rect: rect(hint), text: txt(hint), hidden: hint.hidden, fontSize: getComputedStyle(hint).fontSize} : null,
    homeHint: homeHint ? {rect: rect(homeHint), text: txt(homeHint), fontSize: getComputedStyle(homeHint).fontSize} : null,
    result: result ? {
      hidden: result.hidden, attrHidden: result.hasAttribute('hidden'), display: getComputedStyle(result).display,
      rect: rect(result), type: result.getAttribute('data-result-type'), ariaLive: result.getAttribute('aria-live'),
      text: txt(result) ? txt(result).slice(0, 200) : ''
    } : null,
    presetLabel: q('.preset-label') ? txt(q('.preset-label')) : null,
    presets: qa('.preset-btn').map(b => ({text: txt(b), rect: rect(b), visible: b.getBoundingClientRect().height > 0})),
    presetMore: q('details.preset-more summary') ? {rect: rect(q('details.preset-more summary')), text: txt(q('details.preset-more summary'))} : null
  };

  // ---- directory rows ----
  const dirRows = qa('.dir-row').map(row => {
    const bar = row.querySelector('.stacked-bar');
    const segs = bar ? Array.from(bar.children).map(s => ({cls: s.className, width: R(s.getBoundingClientRect().width), style: s.getAttribute('style') || ''})) : [];
    const counts = Array.from(row.querySelectorAll('.dir-counts b')).map(b => Number(b.textContent));
    const abbr = row.querySelector('.dir-abbr'), main = row.querySelector('.dir-main'), stats = row.querySelector('.dir-stats');
    const action = row.querySelector('.dir-action'), name = row.querySelector('.dir-name'), compact = row.querySelector('.dir-compact');
    return {
      abbr: txt(abbr), name: txt(name), compact: txt(compact),
      row: rect(row), abbrRect: rect(abbr), main: rect(main), nameRect: rect(name), compactRect: rect(compact),
      stats: rect(stats), bar: rect(bar),
      barDisplay: bar ? getComputedStyle(bar).display : null,
      segments: segs, counts: counts, countsSum: counts.reduce((a, b) => a + b, 0),
      countsText: txt(row.querySelector('.dir-counts')),
      action: rect(action), actionText: txt(action),
      actionFontSize: action ? getComputedStyle(action).fontSize : null,
      countsFontSize: row.querySelector('.dir-counts') ? getComputedStyle(row.querySelector('.dir-counts')).fontSize : null,
      compactFontSize: compact ? getComputedStyle(compact).fontSize : null
    };
  });

  // ---- section rhythm ----
  const sectionSel = ['#professions', '#explore', '#rn-examples', '#changes', '#guides', '#playbook', '#faq', '.home-trust-section', '.site-footer'];
  const sections = [];
  sectionSel.forEach(sel => {
    const el = q(sel);
    if (!el) return;
    const cs = getComputedStyle(el);
    sections.push({sel: sel, rect: rect(el), paddingTop: cs.paddingTop, paddingBottom: cs.paddingBottom,
                   h2: el.querySelector('h2') ? getComputedStyle(el.querySelector('h2')).fontSize : null});
  });

  // ---- typography samples ----
  const typeSel = {
    body: 'body', h1: 'h1', h2: '.home-section h2', h3: '.dir-name', lede: '.home-lede',
    dirCompact: '.dir-compact', dirCounts: '.dir-counts', proof: '.home-proof li',
    checkerHint: '.checker-hint', fieldLabel: '.field label', select: '.field select', button: '.form-actions .btn',
    preset: '.preset-btn', eyebrow: '.home-eyebrow', footerNote: '.footer-note', topline: '.topline',
    jobEmployer: '.job-employer', jobTitle: '.job-row h3', jobQuote: '.job-quote', changeDate: '.change-date'
  };
  const typography = {};
  Object.keys(typeSel).forEach(k => {
    const el = q(typeSel[k]);
    if (!el) return;
    const cs = getComputedStyle(el);
    typography[k] = {selector: typeSel[k], fontSize: cs.fontSize, lineHeight: cs.lineHeight, fontWeight: cs.fontWeight, color: cs.color};
  });

  // ---- overflow ----
  const offenders = [];
  for (const el of Array.from(document.querySelectorAll('body *'))) {
    const r = el.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) continue;
    if (r.right > vw + 1) {
      let p = el.parentElement, clipped = false;
      while (p) {
        const pcs = getComputedStyle(p);
        if (/(auto|scroll|hidden)/.test(pcs.overflowX + pcs.overflow)) { clipped = true; break; }
        p = p.parentElement;
      }
      if (clipped) continue;
      offenders.push({tag: el.tagName.toLowerCase(), cls: String(el.className || '').slice(0, 60), right: R(r.right)});
      if (offenders.length >= 6) break;
    }
  }

  return JSON.stringify({
    url: location.pathname + location.search,
    viewport: {width: vw, height: vh},
    page: {
      innerWidth: vw, innerHeight: vh,
      doc_client_width: doc.clientWidth, doc_scroll_width: doc.scrollWidth,
      body_scroll_width: document.body ? document.body.scrollWidth : doc.scrollWidth,
      overflow: doc.scrollWidth > vw + 1, offenders: offenders,
      scroll_height: doc.scrollHeight
    },
    h1: h1Info,
    hero: heroInfo,
    checker: checkerInfo,
    directory: {rows: dirRows, list: rect(q('.dir-list')), section: rect(q('#professions'))},
    sections: sections,
    typography: typography,
    fixed_elements: qa('body *').filter(el => getComputedStyle(el).position === 'fixed' && el.getBoundingClientRect().height > 0)
      .map(el => ({tag: el.tagName.toLowerCase(), cls: String(el.className || '').slice(0, 40)}))
  });
})()
"""

BOX_JS = r"""
(() => {
  const box = document.querySelector('[data-checker-result]');
  if (!box) return JSON.stringify(null);
  const R = n => Math.round(n * 100) / 100;
  const r = box.getBoundingClientRect();
  const hint = document.querySelector('[data-checker-hint]');
  const homeHint = document.querySelector('[data-checker-home-hint]');
  return JSON.stringify({
    hidden: box.hidden, attrHidden: box.hasAttribute('hidden'), display: getComputedStyle(box).display,
    type: box.getAttribute('data-result-type'), ariaLive: box.getAttribute('aria-live'),
    verdict: ((box.querySelector('.result-verdict') || {}).innerText || '').trim(),
    tags: Array.from(box.querySelectorAll('.result-tag')).map(e => (e.innerText || '').trim()),
    text: (box.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 700),
    links: Array.from(box.querySelectorAll('a')).map(a => ({href: a.getAttribute('href'), text: (a.innerText || '').trim().slice(0, 60)})),
    rect: {top: R(r.top), bottom: R(r.bottom), left: R(r.left), right: R(r.right), height: R(r.height), width: R(r.width)},
    inViewport: r.height > 0 && r.bottom > 0 && r.top < window.innerHeight,
    fullyInViewport: r.height > 0 && r.top >= 0 && r.bottom <= window.innerHeight,
    fullyInViewportTolerance: r.height > 0 && r.top >= -1.5 && r.bottom <= window.innerHeight + 1.5,
    scrollY: Math.round(window.scrollY),
    path: location.pathname + location.search,
    checkerReady: document.documentElement.getAttribute('data-checker-ready') || '',
    hint: hint ? {hidden: hint.hidden, text: (hint.textContent || '').trim()} : null,
    homeHint: homeHint ? (homeHint.textContent || '').trim() : null
  });
})()
"""


def read_box(cdp: CDP) -> dict:
    return json.loads(cdp.evaluate(BOX_JS))


def submit_home(cdp: CDP, compact: str = "nlc", home: str = "TX", target: str = "CA") -> dict:
    js = r"""
(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const form = document.querySelector('[data-checker]');
  const box = form.querySelector('[data-checker-result]');
  const set = (sel, v) => { const el = form.querySelector(sel); el.value = v; el.dispatchEvent(new Event('change', {bubbles: true})); };
  const before = {scrollY: Math.round(window.scrollY), path: location.pathname + location.search};
  set('[data-checker-compact]', __COMPACT__); set('[data-checker-home]', __HOME__); set('[data-checker-target]', __TARGET__);
  form.querySelector('button[type="submit"]').click();
  for (let i = 0; i < 80; i++) {
    await sleep(50);
    if (!box.hidden && box.getAttribute('data-result-type') !== 'idle' && (box.innerText || '').trim()) break;
  }
  // let any smooth scrollIntoView({block: 'nearest'}) settle before reading positions
  let lastY = window.scrollY, stable = 0;
  for (let i = 0; i < 40; i++) {
    await sleep(60);
    const y = window.scrollY;
    if (Math.abs(y - lastY) < 1) { stable++; if (stable >= 3) break; } else { stable = 0; lastY = y; }
  }
  return JSON.stringify({before: before, after: {scrollY: Math.round(window.scrollY), path: location.pathname + location.search}});
})()
"""
    js = (
        js.replace("__COMPACT__", json.dumps(compact))
        .replace("__HOME__", json.dumps(home))
        .replace("__TARGET__", json.dumps(target))
    )
    res = json.loads(cdp.evaluate(js, await_promise=True))
    res["box"] = read_box(cdp)
    return res


def submit_home_invalid(cdp: CDP) -> dict:
    js = r"""
(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const form = document.querySelector('[data-checker]');
  const set = (sel, v) => { const el = form.querySelector(sel); el.value = v; el.dispatchEvent(new Event('change', {bubbles: true})); };
  const before = {scrollY: Math.round(window.scrollY), path: location.pathname + location.search};
  set('[data-checker-compact]', 'nlc'); set('[data-checker-home]', ''); set('[data-checker-target]', '');
  form.querySelector('button[type="submit"]').click();
  await sleep(350);
  return JSON.stringify({before: before, after: {scrollY: Math.round(window.scrollY), path: location.pathname + location.search}});
})()
"""
    res = json.loads(cdp.evaluate(js, await_promise=True))
    res["box"] = read_box(cdp)
    return res


HINT_SYNC_JS = r"""
(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const form = document.querySelector('[data-checker]');
  const sel = form.querySelector('[data-checker-compact]');
  const hint = document.querySelector('[data-checker-home-hint]');
  const out = [];
  for (const v of ['', 'nlc', 'psypact', 'counseling', 'social-work', 'pt', 'imlc']) {
    sel.value = v; sel.dispatchEvent(new Event('change', {bubbles: true}));
    await sleep(30);
    out.push({compact: v, hint: hint ? (hint.textContent || '').trim() : null});
  }
  sel.value = ''; sel.dispatchEvent(new Event('change', {bubbles: true}));
  return JSON.stringify(out);
})()
"""

PRESETS_JS = r"""
(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const form = document.querySelector('[data-checker]');
  const box = form.querySelector('[data-checker-result]');
  const out = [];
  for (const btn of Array.from(document.querySelectorAll('[data-preset]'))) {
    btn.click();
    let last = null;
    for (let i = 0; i < 60; i++) {
      await sleep(40);
      if (box.getAttribute('data-result-type') !== 'idle' && ((box.querySelector('.result-verdict') || {}).innerText || '').trim()) {
        last = {
          id: btn.getAttribute('data-preset'),
          label: (btn.innerText || '').replace(/\s+/g, ' ').trim(),
          type: box.getAttribute('data-result-type'),
          verdict: ((box.querySelector('.result-verdict') || {}).innerText || '').trim(),
          hidden: box.hidden,
          links: box.querySelectorAll('a').length
        };
        break;
      }
    }
    out.push(last || {id: btn.getAttribute('data-preset'), type: 'missing'});
  }
  return JSON.stringify(out);
})()
"""


def jobs_resources(cdp: CDP) -> list[str]:
    return json.loads(
        cdp.evaluate(
            "JSON.stringify(performance.getEntriesByType('resource').map(e => e.name).filter(n => n.indexOf('/api/') !== -1 || n.indexOf('jobs') !== -1))"
        )
    )


def read_live(cdp: CDP) -> dict:
    return json.loads(
        cdp.evaluate(
            r"""(() => {
  const R = n => Math.round(n * 100) / 100;
  const sec = document.querySelector('#rn-examples');
  const root = document.querySelector('[data-jobs-live]');
  const status = document.querySelector('[data-jobs-live-status]');
  const list = document.querySelector('[data-jobs-live-list]');
  const cards = Array.from(document.querySelectorAll('[data-jobs-live-list] .job-row'));
  const txt = el => el ? (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim() : '';
  return JSON.stringify({
    sectionPresent: !!sec,
    mode: sec ? sec.getAttribute('data-jobs-mode') : null,
    rootPresent: !!root,
    api: root ? root.getAttribute('data-jobs-api') : null,
    ttlHours: root ? root.getAttribute('data-jobs-ttl-hours') : null,
    refreshMinutes: root ? root.getAttribute('data-jobs-refresh-minutes') : null,
    maxItems: root ? root.getAttribute('data-jobs-max-items') : null,
    statusHidden: status ? status.hidden : null,
    statusState: status ? status.getAttribute('data-state') : null,
    statusText: txt(status),
    listAriaLive: list ? list.getAttribute('aria-live') : null,
    cardCount: cards.length,
    cards: cards.map(c => ({
      jobId: c.getAttribute('data-job-id'),
      rule: c.getAttribute('data-compact-rule'),
      employer: txt(c.querySelector('.job-employer')),
      title: txt(c.querySelector('h3')),
      tag: txt(c.querySelector('.job-tag')),
      facts: Array.from(c.querySelectorAll('.job-facts dt')).map(d => txt(d)),
      quote: txt(c.querySelector('.job-quote'))
    })),
    sectionText: txt(sec).slice(0, 1600),
    sectionRect: sec ? (() => { const r = sec.getBoundingClientRect(); return {top: R(r.top + window.scrollY), height: R(r.height)}; })() : null,
    hasJobsScript: Array.from(document.querySelectorAll('script[src]')).map(s => s.getAttribute('src')).filter(s => s && s.indexOf('jobs') !== -1),
    resources: performance.getEntriesByType('resource').map(e => e.name).filter(n => n.indexOf('/api/') !== -1 || n.indexOf('jobs') !== -1)
  });
})()"""
        )
    )


def wait_live(cdp: CDP, predicate, timeout: float = 15.0, interval: float = 0.25):
    deadline = time.time() + timeout
    last = read_live(cdp)
    while time.time() < deadline:
        if predicate(last):
            return last
        time.sleep(interval)
        last = read_live(cdp)
    return last


def http_get_json(url: str):
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            return {"status": r.status, "headers": dict(r.headers), "body": json.loads(r.read().decode("utf-8"))}
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        try:
            parsed = json.loads(body)
        except Exception:
            parsed = body
        return {"status": e.code, "headers": dict(e.headers), "body": parsed}


def prepare_expired_data(ttl_hours: int = 48, seconds_to_expiry: int = 16) -> str:
    (EXPIRED_DATA / "store").mkdir(parents=True, exist_ok=True)
    shutil.copytree(DATA_DIR / "published", EXPIRED_DATA / "published", dirs_exist_ok=True)
    store = json.loads((DATA_DIR / "store" / "jobs.json").read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc)
    lv = now - timedelta(hours=ttl_hours) + timedelta(seconds=seconds_to_expiry)
    lv_s = lv.strftime("%Y-%m-%dT%H:%M:%SZ")
    vu_s = (lv + timedelta(hours=ttl_hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for rec in store["records"].values():
        if rec.get("status") == "verified":
            rec["last_verified_at"] = lv_s
            rec["valid_until"] = vu_s
    store_path = EXPIRED_DATA / "store" / "jobs.json"
    jobs_store.save_store(store, str(store_path))
    pub = jobs_publish.publish(
        store,
        now=now,
        out_dir=str(EXPIRED_DATA / "published"),
        cfg=jobs_config.load_config(),
        generated_at=lv_s,
        store_path=str(store_path),
    )
    if not pub.get("ok"):
        raise RuntimeError(f"expired fixture publish failed: {pub}")
    return vu_s


def prepare_close_data() -> Path:
    (CLOSE_DATA / "store").mkdir(parents=True, exist_ok=True)
    shutil.copytree(DATA_DIR / "published", CLOSE_DATA / "published", dirs_exist_ok=True)
    shutil.copy2(DATA_DIR / "store" / "jobs.json", CLOSE_DATA / "store" / "jobs.json")
    return CLOSE_DATA


# ---------------------------------------------------------------------------
# Screenshots + metrics (default off build and d384f19 baseline)
# ---------------------------------------------------------------------------


def capture_default(cdp: CDP, base: str, metrics: dict) -> None:
    after = {}
    shot_map = {
        "desktop": "after-desktop.png",
        "laptop": "after-laptop.png",
        "tablet": "after-tablet.png",
        "mobile": "after-mobile.png",
        "mobile-small": "after-mobile-360.png",
    }
    for name, vp in VIEWPORTS.items():
        cdp.set_viewport(vp)
        goto(cdp, base, "/")
        wait(0.45)
        after[name] = json.loads(cdp.evaluate(MEASURE_JS))
        if name in shot_map:
            shot_png(cdp, SHOTS / shot_map[name])
        if name == "desktop":
            full_shot(cdp, SHOTS / "after-desktop-full.png")
        if name == "mobile":
            full_shot(cdp, SHOTS / "after-mobile-full.png")
    metrics["after"] = after

    # checker idle close-up
    cdp.set_viewport(VIEWPORTS["desktop"])
    goto(cdp, base, "/")
    wait(0.4)
    clip_selector(cdp, SHOTS / "checker-idle.png", ".home-hero", 0, 0)

    # profession directory close-up
    clip_selector(cdp, SHOTS / "profession-directory.png", "#professions", 18, 18)

    # mobile navigation open
    cdp.set_viewport(VIEWPORTS["mobile"])
    goto(cdp, base, "/")
    cdp.evaluate("document.querySelector('.nav-toggle').click()")
    wait(0.35)
    shot_png(cdp, SHOTS / "mobile-navigation.png")
    cdp.evaluate("document.querySelector('.nav-toggle').click()")
    wait(0.2)


def capture_baseline(cdp: CDP, base: str, metrics: dict) -> None:
    before = {}
    for name, vp in VIEWPORTS.items():
        cdp.set_viewport(vp)
        goto(cdp, base, "/")
        wait(0.45)
        before[name] = json.loads(cdp.evaluate(MEASURE_JS))
        if name == "desktop":
            shot_png(cdp, SHOTS / "before-desktop.png")
        if name == "mobile":
            shot_png(cdp, SHOTS / "before-mobile.png")
    metrics["before"] = before


# ---------------------------------------------------------------------------
# Checker / interaction / responsive audit on the off build
# ---------------------------------------------------------------------------


def audit_checker(cdp: CDP, base: str, audit: dict) -> None:
    out: dict = {}
    cdp.set_viewport(VIEWPORTS["desktop"])

    # 1) full deep link on the dedicated checker page
    goto(cdp, base, "/tools/checker/?compact=nlc&home=TX&target=CA")
    wait(0.4)
    out["deep_link"] = read_box(cdp)

    # 2) presets on the dedicated page
    goto(cdp, base, "/tools/checker/")
    wait(0.3)
    out["presets"] = json.loads(cdp.evaluate(PRESETS_JS, await_promise=True))

    # 3) partial deep links
    goto(cdp, base, "/tools/checker/?compact=nlc&target=CA")
    wait(0.3)
    out["partial_missing_home"] = read_box(cdp)
    goto(cdp, base, "/tools/checker/?compact=nlc")
    wait(0.3)
    out["partial_only_compact"] = read_box(cdp)

    # 4) home: hint sync per profession + idle state
    goto(cdp, base, "/")
    wait(0.3)
    out["hint_sync"] = json.loads(cdp.evaluate(HINT_SYNC_JS, await_promise=True))
    out["home_idle"] = read_box(cdp)

    # 5) home: inline submit (desktop) -> also used for checker-result.png
    out["home_inline"] = submit_home(cdp, "nlc", "TX", "CA")
    wait(0.25)
    ensure_visible = json.loads(
        cdp.evaluate(
            r"""(() => {
  const box = document.querySelector('[data-checker-result]');
  const r = box.getBoundingClientRect();
  let scrolled = false;
  if (r.bottom > window.innerHeight || r.top < 0) { box.scrollIntoView({block: 'nearest'}); scrolled = true; }
  return JSON.stringify({scrolled_for_screenshot: scrolled});
})()"""
        )
    )
    out["home_inline"]["screenshot_adjust"] = ensure_visible
    wait(0.25)
    shot_png(cdp, SHOTS / "checker-result.png")
    out["home_inline_after_scroll"] = read_box(cdp)

    # 6) home: invalid submit restores compact initial state
    goto(cdp, base, "/")
    wait(0.3)
    out["home_invalid"] = submit_home_invalid(cdp)

    # 7) mobile inline submit: result must land in a visible position
    cdp.set_viewport(VIEWPORTS["mobile"])
    goto(cdp, base, "/")
    wait(0.35)
    out["mobile_inline"] = submit_home(cdp, "nlc", "TX", "CA")
    wait(0.25)
    out["mobile_inline_after"] = read_box(cdp)

    cdp.set_viewport(VIEWPORTS["desktop"])
    audit["checker"] = out


def audit_mobile_nav(cdp: CDP, base: str, audit: dict) -> None:
    cdp.set_viewport(VIEWPORTS["mobile"])
    goto(cdp, base, "/")
    res: dict = {}

    def state():
        return json.loads(
            cdp.evaluate(
                r"""(() => {
  const t = document.querySelector('.nav-toggle');
  const n = document.querySelector('#primary-nav');
  const a = document.activeElement;
  const R = n.getBoundingClientRect();
  return JSON.stringify({
    expanded: t.getAttribute('aria-expanded'),
    label: t.getAttribute('aria-label'),
    nav_display: getComputedStyle(n).display,
    nav_rect: {top: Math.round(R.top), height: Math.round(R.height), width: Math.round(R.width)},
    toggle_height: Math.round(t.getBoundingClientRect().height),
    toggle_display: getComputedStyle(t).display,
    focus_tag: a ? a.tagName.toLowerCase() : '',
    focus_text: a ? (a.innerText || a.getAttribute('aria-label') || '').trim().slice(0, 40) : '',
    focus_in_nav: !!(a && a.closest && a.closest('#primary-nav')),
    focus_on_toggle: a === t,
    links: n.querySelectorAll('a').length
  });
})()"""
            )
        )

    res["initial"] = state()
    # keyboard: focus toggle, press Enter (real key event with text so Chrome activates the button)
    cdp.evaluate("document.querySelector('.nav-toggle').focus()")
    wait(0.1)
    cdp.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13, "nativeVirtualKeyCode": 13, "text": "\r"})
    cdp.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13, "nativeVirtualKeyCode": 13})
    wait(0.35)
    res["after_enter"] = state()
    # Escape closes and returns focus
    cdp.call("Input.dispatchKeyEvent", {"type": "rawKeyDown", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27})
    cdp.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27})
    wait(0.3)
    res["after_escape"] = state()
    # Space also activates the toggle
    cdp.call("Input.dispatchKeyEvent", {"type": "rawKeyDown", "key": " ", "code": "Space", "windowsVirtualKeyCode": 32})
    cdp.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": " ", "code": "Space", "windowsVirtualKeyCode": 32})
    wait(0.35)
    res["after_space"] = state()
    cdp.call("Input.dispatchKeyEvent", {"type": "rawKeyDown", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27})
    cdp.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27})
    wait(0.3)
    res["after_escape_2"] = state()
    # touch / pointer tap (synthesized touch on the toggle)
    cdp.evaluate(
        r"""(() => {
  const t = document.querySelector('.nav-toggle');
  const r = t.getBoundingClientRect();
  const x = r.left + r.width / 2, y = r.top + r.height / 2;
  const mk = (type) => new TouchEvent(type, {bubbles: true, cancelable: true, touches: type === 'touchend' ? [] : [new Touch({identifier: 1, target: t, clientX: x, clientY: y})], targetTouches: type === 'touchend' ? [] : [new Touch({identifier: 1, target: t, clientX: x, clientY: y})], changedTouches: [new Touch({identifier: 1, target: t, clientX: x, clientY: y})]});
  t.dispatchEvent(mk('touchstart')); t.dispatchEvent(mk('touchend'));
  t.click();
})()"""
    )
    wait(0.3)
    res["after_touch_tap"] = state()
    # tap again to close
    cdp.evaluate("document.querySelector('.nav-toggle').click()")
    wait(0.25)
    res["after_second_tap"] = state()
    # resize to desktop closes an open menu
    cdp.evaluate("document.querySelector('.nav-toggle').click()")
    wait(0.2)
    cdp.set_viewport(VIEWPORTS["desktop"])
    wait(0.3)
    res["after_resize_desktop"] = state()
    audit["mobile_nav"] = res


def audit_keyboard_tabs(cdp: CDP, base: str, audit: dict) -> None:
    cdp.set_viewport(VIEWPORTS["desktop"])
    goto(cdp, base, "/")
    cdp.evaluate("document.activeElement && document.activeElement.blur && document.activeElement.blur(); window.scrollTo(0,0);")
    seq = []
    for _ in range(12):
        cdp.call("Input.dispatchKeyEvent", {"type": "rawKeyDown", "key": "Tab", "code": "Tab", "windowsVirtualKeyCode": 9})
        cdp.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Tab", "code": "Tab", "windowsVirtualKeyCode": 9})
        wait(0.06)
        seq.append(
            json.loads(
                cdp.evaluate(
                    r"""(() => {
  const a = document.activeElement;
  if (!a || a === document.body) return JSON.stringify({tag: 'body'});
  const cs = getComputedStyle(a);
  return JSON.stringify({tag: a.tagName.toLowerCase(), cls: String(a.className || '').slice(0, 40),
    text: (a.innerText || a.getAttribute('aria-label') || '').trim().slice(0, 40),
    href: a.getAttribute('href') || '', name: a.getAttribute('name') || '', outline: cs.outlineStyle});
})()"""
                )
            )
        )
    audit["keyboard_tabs"] = seq


def audit_zoom_and_font(cdp: CDP, base: str, audit: dict) -> None:
    zoom_out = {}
    for label, vp in (("720x450", {"width": 720, "height": 450, "device_scale_factor": 1, "mobile": False}),
                      ("640x400", {"width": 640, "height": 400, "device_scale_factor": 1, "mobile": False})):
        cdp.set_viewport(vp)
        goto(cdp, base, "/")
        wait(0.4)
        m = json.loads(cdp.evaluate(MEASURE_JS))
        ov = json.loads(cdp.evaluate(OVERFLOW_JS))
        submit = submit_home(cdp, "nlc", "TX", "CA")
        zoom_out[label] = {
            "viewport": vp,
            "description": "CSS layout viewport when a 1440x900 window is zoomed to 200% (720x450)" if label == "720x450" else "1280x800 window at 200% zoom (640x400)",
            "overflow": ov,
            "h1": m["h1"],
            "button": m["checker"]["button"],
            "selects": {"home": m["checker"]["home"]["rect"], "target": m["checker"]["target"]["rect"], "home_target": m["checker"]["home_target"]},
            "nav_toggle": m["hero"]["navToggle"],
            "result": submit["box"],
        }
    audit["zoom_200"] = zoom_out

    # Browser default font-size preference (Chrome setting "Font size")
    cdp.set_viewport(VIEWPORTS["desktop"])
    goto(cdp, base, "/")
    wait(0.3)
    base_metrics = json.loads(cdp.evaluate(MEASURE_JS))
    font_out = {
        "before": {
            "h1_font": base_metrics["h1"]["fontSize"],
            "lede_font": base_metrics["hero"]["lede"]["fontSize"] if base_metrics["hero"]["lede"] else None,
            "body_font": base_metrics["typography"].get("body", {}).get("fontSize"),
            "doc_scroll_width": base_metrics["page"]["doc_scroll_width"],
            "overflow": base_metrics["page"]["overflow"],
        }
    }
    try:
        cdp.call("Page.setFontSizes", {"fontSizes": {"standard": 24, "fixed": 18}})
        goto(cdp, base, "/")
        wait(0.3)
        m2 = json.loads(cdp.evaluate(MEASURE_JS))
        font_out["cdp_supported"] = True
        font_out["after_standard_24px"] = {
            "h1_font": m2["h1"]["fontSize"],
            "lede_font": m2["hero"]["lede"]["fontSize"] if m2["hero"]["lede"] else None,
            "body_font": m2["typography"].get("body", {}).get("fontSize"),
            "doc_scroll_width": m2["page"]["doc_scroll_width"],
            "overflow": m2["page"]["overflow"],
            "button_bottom": m2["checker"]["button"]["rect"]["bottom"] if m2["checker"]["button"] else None,
        }
        cdp.call("Page.setFontSizes", {"fontSizes": {"standard": 16, "fixed": 13}})
    except Exception as exc:  # noqa: BLE001
        font_out["cdp_supported"] = False
        font_out["error"] = str(exc)
    audit["font_size_preference"] = font_out


def audit_scroll_touch_dropdown(cdp: CDP, base: str, audit: dict) -> None:
    cdp.set_viewport(VIEWPORTS["mobile"])
    goto(cdp, base, "/")
    wait(0.4)
    res: dict = {}

    def sy():
        return json.loads(cdp.evaluate("JSON.stringify({scrollY: Math.round(window.scrollY), docOverflow: getComputedStyle(document.documentElement).overflowY, bodyOverflow: getComputedStyle(document.body).overflowY})"))

    res["initial"] = sy()
    cdp.call("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": 195, "y": 520, "deltaX": 0, "deltaY": 420})
    wait(0.5)
    res["after_wheel"] = sy()
    # touch swipe up
    cdp.call("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": 195, "y": 640}]})
    for y in (590, 540, 490, 440, 390):
        cdp.call("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": 195, "y": y}]})
        wait(0.03)
    cdp.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    wait(0.6)
    res["after_touch_swipe"] = sy()
    # native select via keyboard
    before_val = cdp.evaluate("document.querySelector('[data-checker-home]').value")
    cdp.evaluate("window.scrollTo(0,0); document.querySelector('[data-checker-home]').focus()")
    wait(0.15)
    for _ in range(2):
        cdp.call("Input.dispatchKeyEvent", {"type": "rawKeyDown", "key": "ArrowDown", "code": "ArrowDown", "windowsVirtualKeyCode": 40})
        cdp.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "ArrowDown", "code": "ArrowDown", "windowsVirtualKeyCode": 40})
        wait(0.1)
    after_val = cdp.evaluate("document.querySelector('[data-checker-home]').value")
    res["select_keyboard"] = {"before": before_val, "after": after_val, "changed": before_val != after_val}
    audit["scroll_touch_dropdown"] = res


def audit_overflow(cdp: CDP, base: str, audit: dict) -> None:
    vps = dict(VIEWPORTS)
    vps["zoom-200"] = {"width": 720, "height": 450, "device_scale_factor": 1, "mobile": False}
    out = {}
    for name, vp in vps.items():
        cdp.set_viewport(vp)
        rows = {}
        for path in PAGES:
            goto(cdp, base, path)
            wait(0.2)
            rows[path] = json.loads(cdp.evaluate(OVERFLOW_JS))
        out[name] = {"viewport": vp, "pages": rows}
    audit["overflow"] = out


# ---------------------------------------------------------------------------
# Live jobs scenarios (P0-01 / J01-J10)
# ---------------------------------------------------------------------------


def audit_jobs(cdp: CDP, audit: dict) -> None:
    out: dict = {}
    live_dist = PREVIEW / "live"
    desktop = VIEWPORTS["desktop"]

    # ---- live normal (J02) + no-JS (J01) + API contract ----
    srv, _th, base = start_srv(live_dist, data_dir=DATA_DIR)
    try:
        api = http_get_json(base + "/api/jobs/remote-rn")
        payload = api["body"] if isinstance(api["body"], dict) else {}
        out["api"] = {
            "status_code": api["status"],
            "cache_control": api["headers"].get("Cache-Control"),
            "content_type": api["headers"].get("Content-Type"),
            "x_content_type_options": api["headers"].get("X-Content-Type-Options"),
            "payload_status": payload.get("status"),
            "total": payload.get("total"),
            "employer_count": payload.get("employer_count"),
            "valid_until": payload.get("valid_until"),
            "job_keys": sorted((payload.get("jobs") or [{}])[0].keys()) if payload.get("jobs") else [],
            "titles": [j.get("title") for j in (payload.get("jobs") or [])[:5]],
        }

        cdp.set_viewport(desktop)
        goto(cdp, base, "/")
        live = wait_live(cdp, lambda s: s["cardCount"] >= 1 and s["statusHidden"] is True, timeout=15)
        out["live"] = live
        wait(0.3)
        clip_selector(cdp, SHOTS / "jobs-live.png", "#rn-examples", 24, 24)

        # no-JS in the same live build
        cdp.call("Emulation.setScriptExecutionDisabled", {"value": True})
        try:
            cdp.call("Page.navigate", {"url": base + "/"})
            wait(1.6)
            nojs = json.loads(
                cdp.evaluate(
                    r"""(() => {
  const sec = document.querySelector('#rn-examples');
  const txt = el => el ? (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim() : '';
  const ns = document.querySelector('.jobs-live-noscript');
  const nr = ns ? ns.getBoundingClientRect() : null;
  const form = document.querySelector('[data-checker]');
  const status = document.querySelector('[data-jobs-live-status]');
  const bodyText = document.body ? document.body.innerText : '';
  return JSON.stringify({
    jobRows: document.querySelectorAll('.job-row').length,
    listChildren: (document.querySelector('[data-jobs-live-list]') || {children: []}).children.length,
    sectionLinks: sec ? sec.querySelectorAll('a').length : -1,
    noscript_present: !!ns,
    noscript_visible: !!(nr && nr.height > 0 && nr.width > 0),
    noscript_text: txt(ns),
    status_state: status ? status.getAttribute('data-state') : null,
    status_display: status ? getComputedStyle(status).display : null,
    status_text: txt(status),
    section_text: txt(sec),
    body_text_length: bodyText.length,
    has_home_jobs_script_tag: Array.from(document.querySelectorAll('script[src]')).some(s => (s.getAttribute('src') || '').indexOf('home-jobs') !== -1),
    checker: form ? {action: form.getAttribute('action'), method: (form.getAttribute('method') || 'get').toUpperCase(), selects: Array.from(form.querySelectorAll('select')).map(s => s.name), submit: txt(form.querySelector('button[type="submit"]'))} : null,
    dir_rows: document.querySelectorAll('.dir-row').length,
    h1: txt(document.querySelector('h1')),
    sectionRect: sec ? (() => { const r = sec.getBoundingClientRect(); return {top: r.top + window.scrollY, height: r.height}; })() : null
  });
})()"""
                )
            )
            titles = [t for t in (out.get("api", {}).get("titles") or []) if t]
            nojs["live_titles_found_in_body"] = [t for t in titles if t in (nojs.get("section_text") or "")]
            nojs["apply_word_in_section"] = "apply" in (nojs.get("section_text") or "").lower()
            out["no_js"] = nojs
            clip_selector(cdp, SHOTS / "jobs-no-js.png", "#rn-examples", 24, 24)
        finally:
            cdp.call("Emulation.setScriptExecutionDisabled", {"value": False})
    finally:
        stop_srv(srv)

    # ---- off mode: zero job requests (J07) ----
    srv, _th, base = start_srv(DEFAULT_DIST, data_dir=DATA_DIR)
    try:
        cdp.set_viewport(desktop)
        goto(cdp, base, "/")
        wait(1.2)
        out["off"] = json.loads(
            cdp.evaluate(
                r"""(() => {
  return JSON.stringify({
    sectionPresent: !!document.querySelector('#rn-examples'),
    liveRootPresent: !!document.querySelector('[data-jobs-live]'),
    jobRows: document.querySelectorAll('.job-row').length,
    scripts: Array.from(document.querySelectorAll('script[src]')).map(s => s.getAttribute('src')),
    resources: performance.getEntriesByType('resource').map(e => e.name).filter(n => n.indexOf('/api/') !== -1 || n.indexOf('jobs') !== -1),
    body_has_apply: /\\bapply\\b/i.test(document.body.innerText || ''),
    text_mentions_rn_jobs: /remote RN/i.test(document.body.innerText || '')
  });
})()"""
            )
        )
    finally:
        stop_srv(srv)

    # ---- sample mode: static research examples, no live assets (J08) ----
    srv, _th, base = start_srv(PREVIEW / "sample", data_dir=DATA_DIR)
    try:
        cdp.set_viewport(desktop)
        goto(cdp, base, "/")
        wait(1.0)
        out["sample"] = json.loads(
            cdp.evaluate(
                r"""(() => {
  const sec = document.querySelector('#rn-examples');
  const txt = el => el ? (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim() : '';
  return JSON.stringify({
    mode: sec ? sec.getAttribute('data-jobs-mode') : null,
    liveRootPresent: !!document.querySelector('[data-jobs-live]'),
    jobRows: document.querySelectorAll('.job-row').length,
    tags: Array.from(document.querySelectorAll('.job-row .job-tag')).map(e => txt(e)),
    notice: txt(sec ? sec.querySelector('.jobs-notice') : null),
    sectionText: txt(sec).slice(0, 900),
    scripts: Array.from(document.querySelectorAll('script[src]')).map(s => s.getAttribute('src')),
    resources: performance.getEntriesByType('resource').map(e => e.name).filter(n => n.indexOf('/api/') !== -1 || n.indexOf('jobs') !== -1)
  });
})()"""
            )
        )
    finally:
        stop_srv(srv)

    # ---- expired while open (J04): jobs expire ~16s after load, page prunes itself ----
    vu_s = prepare_expired_data(seconds_to_expiry=16)
    srv, _th, base = start_srv(live_dist, data_dir=EXPIRED_DATA)
    try:
        cdp.set_viewport(desktop)
        goto(cdp, base, "/")
        first = wait_live(cdp, lambda s: s["cardCount"] >= 1 and s["statusHidden"] is True, timeout=12)
        t0 = time.time()
        out["expired"] = {
            "fixture_valid_until": vu_s,
            "initial": first,
        }
        after = wait_live(cdp, lambda s: s["cardCount"] == 0 and s["statusState"] == "empty", timeout=30, interval=0.2)
        out["expired"]["after"] = after
        out["expired"]["observed_after_seconds"] = round(time.time() - t0, 2)
        out["expired"]["api_after"] = http_get_json(base + "/api/jobs/remote-rn")
        wait(0.3)
        clip_selector(cdp, SHOTS / "jobs-expired.png", "#rn-examples", 24, 24)
    finally:
        stop_srv(srv)

    # ---- API error (J06): unavailable notice, checker still works ----
    srv, _th, base = start_srv(live_dist, data_dir=DATA_DIR, default_mode="error")
    try:
        cdp.set_viewport(desktop)
        goto(cdp, base, "/")
        err = wait_live(cdp, lambda s: s["cardCount"] == 0 and s["statusState"] == "unavailable", timeout=12)
        out["error"] = {"live": err}
        out["error"]["api"] = http_get_json(base + "/api/jobs/remote-rn")
        wait(0.25)
        clip_selector(cdp, SHOTS / "jobs-error.png", "#rn-examples", 24, 24)
        # checker unaffected on the same page
        out["error"]["checker"] = submit_home(cdp, "nlc", "TX", "CA")
    finally:
        stop_srv(srv)

    # ---- close a displayed job, next refresh removes it (J03); rollback cannot revive (J05) ----
    data = prepare_close_data()
    store_path = data / "store" / "jobs.json"
    srv, _th, base = start_srv(live_dist, data_dir=data)
    try:
        cdp.set_viewport(desktop)
        goto(cdp, base, "/")
        initial = wait_live(cdp, lambda s: s["cardCount"] >= 1 and s["statusHidden"] is True, timeout=12)
        displayed_ids = [c["jobId"] for c in initial["cards"]]
        api_now = http_get_json(base + "/api/jobs/remote-rn")
        api_jobs = api_now["body"].get("jobs", []) if isinstance(api_now["body"], dict) else []
        target_id = displayed_ids[0]
        target_job = next((j for j in api_jobs if j.get("source_job_id") == target_id), None)
        employer_id = target_job.get("employer_id") if target_job else None
        out["close_refresh"] = {
            "displayed_before": [{"jobId": c["jobId"], "title": c["title"], "employer": c["employer"]} for c in initial["cards"]],
            "closed_job": {"source_job_id": target_id, "employer_id": employer_id, "title": target_job.get("title") if target_job else None},
        }
        store = json.loads(store_path.read_text(encoding="utf-8"))
        key = jobs_models.job_key(employer_id, target_id)
        store["records"][key]["status"] = "closed"
        jobs_store.save_store(store, str(store_path))
        # trigger a forced refresh the same way the page does on `online`
        cdp.evaluate("window.dispatchEvent(new Event('online'))")
        refreshed = wait_live(cdp, lambda s: s["cardCount"] >= 1 and target_id not in [c["jobId"] for c in s["cards"]], timeout=12)
        out["close_refresh"]["after_refresh"] = refreshed
        out["close_refresh"]["closed_job_removed"] = target_id not in [c["jobId"] for c in refreshed["cards"]]
        out["close_refresh"]["api_after_close"] = http_get_json(base + "/api/jobs/remote-rn")

        # rollback: publish current state, then rollback to previous snapshot
        cfg = jobs_config.load_config()
        now = datetime.now(timezone.utc)
        pub = jobs_publish.publish(store, now=now, out_dir=str(data / "published"), cfg=cfg,
                                   generated_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"), store_path=str(store_path))
        rb = jobs_publish.rollback(out_dir=str(data / "published"), cfg=cfg, now=now, store_path=str(store_path))
        rb_entry = rb.get("entry") or {}
        # reload the page after rollback
        goto(cdp, base, "/")
        after_rb = wait_live(cdp, lambda s: s["cardCount"] >= 1 and s["statusHidden"] is True, timeout=12)
        out["rollback"] = {
            "publish_ok": pub.get("ok"),
            "publish_total": (pub.get("payload") or {}).get("total"),
            "rollback_ok": rb.get("ok"),
            "rollback_restored_total": rb_entry.get("restored_total"),
            "rollback_target_total": rb_entry.get("target_total"),
            "rollback_live_store_checked": rb_entry.get("live_store_checked"),
            "rollback_total": (rb.get("payload") or {}).get("total"),
            "displayed_after_rollback": [{"jobId": c["jobId"], "title": c["title"]} for c in after_rb["cards"]],
            "closed_job_still_absent": target_id not in [c["jobId"] for c in after_rb["cards"]],
            "api_after_rollback": http_get_json(base + "/api/jobs/remote-rn"),
        }
    finally:
        stop_srv(srv)

    audit["jobs"] = out


# ---------------------------------------------------------------------------
# Summary for the metrics JSON
# ---------------------------------------------------------------------------


def spread(values: list[float]) -> float:
    if not values:
        return 0.0
    return round(max(values) - min(values), 2)


def summarize(metrics: dict) -> dict:
    summary: dict = {}

    def per_vp(fn):
        out = {}
        for vp in VIEWPORTS:
            out[vp] = {"before": fn(metrics["before"][vp]), "after": fn(metrics["after"][vp])}
        return out

    def btn(m):
        b = m["checker"]["button"]
        return {"top": b["rect"]["top"], "bottom": b["rect"]["bottom"], "left": b["rect"]["left"], "right": b["rect"]["right"], "height": b["rect"]["height"]} if b else None

    def selects(m):
        h, t = m["checker"]["home"]["rect"], m["checker"]["target"]["rect"]
        if not h or not t:
            return None
        return {
            "home": {"top": h["top"], "bottom": h["bottom"], "left": h["left"], "right": h["right"], "height": h["height"]},
            "target": {"top": t["top"], "bottom": t["bottom"], "left": t["left"], "right": t["right"], "height": t["height"]},
            "top_diff": round(abs(h["top"] - t["top"]), 2),
            "bottom_diff": round(abs(h["bottom"] - t["bottom"]), 2),
            "aligned_within_1px": abs(h["top"] - t["top"]) <= 1 and abs(h["bottom"] - t["bottom"]) <= 1,
        }

    def bars(m):
        rows = m["directory"]["rows"]
        info = []
        for r in rows:
            segs = r["segments"]
            info.append({
                "abbr": r["abbr"],
                "bar_left": r["bar"]["left"], "bar_right": r["bar"]["right"], "bar_width": r["bar"]["width"], "bar_height": r["bar"]["height"],
                "segment_widths": [s["width"] for s in segs],
                "segment_classes": [s["cls"] for s in segs],
                "counts": r["counts"], "counts_sum": r["countsSum"],
            })
        lefts = [x["bar_left"] for x in info]
        rights = [x["bar_right"] for x in info]
        widths = [x["bar_width"] for x in info]
        return {
            "rows": info,
            "left_spread": spread(lefts), "right_spread": spread(rights), "width_spread": spread(widths),
            "start_error_max": round(max(abs(v - lefts[0]) for v in lefts), 2) if lefts else 0,
            "end_error_max": round(max(abs(v - rights[0]) for v in rights), 2) if rights else 0,
        }

    def page(m):
        return {
            "inner_width": m["page"]["innerWidth"], "doc_client_width": m["page"]["doc_client_width"],
            "doc_scroll_width": m["page"]["doc_scroll_width"], "body_scroll_width": m["page"]["body_scroll_width"],
            "overflow": m["page"]["overflow"], "scroll_height": m["page"]["scroll_height"],
        }

    def result_box(m):
        r = m["checker"]["result"]
        return {"hidden": r["hidden"], "display": r["display"], "height": r["rect"]["height"], "width": r["rect"]["width"], "type": r["type"]} if r else None

    summary["query_button"] = per_vp(btn)
    summary["state_selects"] = per_vp(selects)
    summary["directory_bars"] = per_vp(bars)
    summary["page_width"] = per_vp(page)
    summary["result_box_idle"] = per_vp(result_box)

    def hero(m):
        h = m["h1"]
        return {
            "h1_font_size": h["fontSize"] if h else None,
            "h1_lines": h["lines"] if h else None,
            "h1_last_line_words": h["lastLineWords"] if h else None,
            "lede_height": m["hero"]["lede"]["rect"]["height"] if m["hero"]["lede"] else None,
            "card_height": m["hero"]["card"]["height"] if m["hero"]["card"] else None,
            "hero_height": m["hero"]["hero"]["height"] if m["hero"]["hero"] else None,
            "topline_height": m["hero"]["topline"]["height"] if m["hero"]["topline"] else None,
            "header_height": m["hero"]["header"]["height"] if m["hero"]["header"] else None,
        }

    summary["hero"] = per_vp(hero)

    # mobile key element heights (after)
    mob = {}
    for vp in ("mobile", "mobile-small", "small-320"):
        m = metrics["after"][vp]
        c = m["checker"]
        mob[vp] = {
            "viewport": m["viewport"],
            "button_height": c["button"]["rect"]["height"] if c["button"] else None,
            "compact_select_height": c["compact"]["rect"]["height"],
            "home_select_height": c["home"]["rect"]["height"],
            "target_select_height": c["target"]["rect"]["height"],
            "nav_toggle_height": m["hero"]["navToggle"]["rect"]["height"] if m["hero"]["navToggle"] and m["hero"]["navToggle"]["display"] != "none" else None,
            "preset_button_heights": [p["rect"]["height"] for p in c["presets"] if p["visible"]],
            "preset_more_summary_height": c["presetMore"]["rect"]["height"] if c["presetMore"] else None,
            "h1_font_size": m["h1"]["fontSize"] if m["h1"] else None,
            "lede_font_size": m["hero"]["lede"]["fontSize"] if m["hero"]["lede"] else None,
            "body_font_size": m["typography"].get("body", {}).get("fontSize"),
            "doc_scroll_width": m["page"]["doc_scroll_width"],
            "inner_width": m["page"]["innerWidth"],
            "overflow": m["page"]["overflow"],
        }
    summary["mobile_key_heights"] = mob

    summary["fixed_elements_after"] = {vp: metrics["after"][vp]["fixed_elements"] for vp in VIEWPORTS}
    summary["typography_after_desktop"] = metrics["after"]["desktop"]["typography"]
    return summary


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> int:
    DOCS.mkdir(parents=True, exist_ok=True)
    SHOTS.mkdir(parents=True, exist_ok=True)
    print("[1/5] building before (d384f19) and after (working tree) sites ...", flush=True)
    ensure_before()
    ensure_after()

    metrics: dict = {
        "captured_at": now_iso(),
        "coordinate_space": "CSS px; viewport coordinates from getBoundingClientRect() with page scrolled to top; doc_top/doc_bottom add window.scrollY for below-the-fold elements.",
        "baseline": {"commit": BASELINE_COMMIT, "built_from": ".tmp/m13-before-dist (git archive d384f19)", "jobs_mode": "off"},
        "after": {"commit": "working tree on feature/v2-homepage (parent d384f19)", "built_from": "site/dist (jobs mode off)", "jobs_mode": "off"},
        "viewports": VIEWPORTS,
    }
    audit: dict = {"captured_at": now_iso(), "baseline_commit": BASELINE_COMMIT}

    with ChromeSession(CDP_PORT):
        cdp = CDP(CDP_PORT)
        try:
            # ---- default off build (after) ----
            print("[2/5] capturing after screenshots + layout metrics (off build) ...", flush=True)
            srv, _th, base = start_srv(DEFAULT_DIST, data_dir=DATA_DIR)
            try:
                capture_default(cdp, base, metrics)
                audit_checker(cdp, base, audit)
                audit_mobile_nav(cdp, base, audit)
                audit_keyboard_tabs(cdp, base, audit)
                audit_zoom_and_font(cdp, base, audit)
                audit_scroll_touch_dropdown(cdp, base, audit)
                audit_overflow(cdp, base, audit)
            finally:
                stop_srv(srv)

            # ---- baseline d384f19 ----
            print("[3/5] capturing before screenshots + baseline metrics (d384f19) ...", flush=True)
            srv, _th, base = start_srv(BEFORE_DIST)
            try:
                capture_baseline(cdp, base, metrics)
            finally:
                stop_srv(srv)

            # ---- live jobs scenarios ----
            print("[4/5] capturing live jobs scenarios (live / no-JS / expired / error / close / rollback) ...", flush=True)
            audit_jobs(cdp, audit)
        finally:
            cdp.close()

    print("[5/5] writing metrics + audit ...", flush=True)
    metrics["before"] = metrics.pop("before")
    metrics["after"] = metrics.pop("after")
    metrics["summary"] = summarize(metrics)
    METRICS_OUT.write_text(json.dumps(metrics, indent=2, ensure_ascii=False), encoding="utf-8")
    AUDIT_OUT.write_text(json.dumps(audit, indent=2, ensure_ascii=False), encoding="utf-8")

    shots = sorted(p.name for p in SHOTS.glob("*.png"))
    print(json.dumps({"metrics": str(METRICS_OUT), "audit": str(AUDIT_OUT), "shots": shots, "shot_count": len(shots)}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
