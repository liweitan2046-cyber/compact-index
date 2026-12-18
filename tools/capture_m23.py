#!/usr/bin/env python3
"""M2.3 after-change browser measurements + screenshots (real Chrome via CDP).

Builds the current site in live mode into .tmp/m23-after/live, serves it with
the same-origin M5.1.1 read-time API, and drives headless Chrome to:
  * measure first-job top / intro / toolbar / filter heights at 4 target
    viewports plus tablet and 320px, and check horizontal overflow;
  * exercise the license / preferred / residence-state / combined filters and
    record visible job ids (real data, no mocks);
  * capture the required after-change screenshots into docs/M2.3/screenshots.

Outputs:
  .tmp/m23-after/metrics.json
  .tmp/m23-after/interactions.json
  docs/M2.3/screenshots/*.png

Usage: python -B -X utf8 tools/capture_m23.py
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))

from capture_screenshots import CDP, ChromeSession  # noqa: E402
from capture_m1_screenshots import OVERFLOW_JS, shot_png  # noqa: E402
from capture_m13 import fresh_build, start_srv, stop_srv  # noqa: E402

PREVIEW = ROOT / ".tmp" / "m23-after"
DATA_DIR = ROOT / "data" / "jobs"
SHOTS = ROOT / "docs" / "M2.3" / "screenshots"
CDP_PORT = int(os.environ.get("COMPACT_M23_CDP_PORT", "9346"))

VIEWPORTS = {
    "desktop": {"width": 1440, "height": 900, "device_scale_factor": 1, "mobile": False},
    "laptop": {"width": 1280, "height": 800, "device_scale_factor": 1, "mobile": False},
    "tablet": {"width": 768, "height": 1024, "device_scale_factor": 1, "mobile": True},
    "mobile": {"width": 390, "height": 844, "device_scale_factor": 2, "mobile": True},
    "mobile-small": {"width": 360, "height": 800, "device_scale_factor": 2, "mobile": True},
    "small-320": {"width": 320, "height": 700, "device_scale_factor": 2, "mobile": True},
}

MEASURE_JS = r"""
(() => {
  const R = n => Math.round(n * 100) / 100;
  const rect = sel => { const el = document.querySelector(sel); if (!el) return null;
    const r = el.getBoundingClientRect(); return {top: R(r.top + window.scrollY), height: R(r.height), width: R(r.width)}; };
  const first = document.querySelector('.rn-job');
  const form = document.querySelector('[data-jobs-filters]');
  const toggle = document.querySelector('[data-jobs-filter-toggle]');
  const fr = first ? first.getBoundingClientRect() : null;
  return JSON.stringify({
    width: window.innerWidth, height: window.innerHeight,
    firstJobTop: fr ? R(fr.top + window.scrollY) : null,
    firstJobViewportTop: fr ? R(fr.top) : null,
    firstJobHeight: fr ? R(fr.height) : null,
    introHeight: rect('.jobs-intro') ? rect('.jobs-intro').height : null,
    toolbarHeight: rect('.jobs-toolbar') ? rect('.jobs-toolbar').height : null,
    filterHeight: rect('.jobs-filters') ? rect('.jobs-filters').height : null,
    filterDisplay: form ? getComputedStyle(form).display : null,
    toggleDisplay: toggle ? getComputedStyle(toggle).display : null,
    toggleAria: toggle ? toggle.getAttribute('aria-expanded') : null,
    cards: document.querySelectorAll('.rn-job').length,
    countText: (document.querySelector('[data-jobs-count]') || {}).textContent || '',
    docScrollWidth: document.documentElement.scrollWidth,
    innerWidth: window.innerWidth,
    scrollHeight: document.documentElement.scrollHeight,
    h1Count: document.querySelectorAll('h1').length,
    h1: (document.querySelector('h1') || {}).textContent || '',
    eyebrowCount: document.querySelectorAll('.home-eyebrow').length,
    firstTitle: first ? ((first.querySelector('.rn-job-title') || {}).textContent || '').trim() : null,
    firstKey: first ? ((first.querySelector('.rn-key') || {}).innerText || '').replace(/\s+/g, ' ').trim() : null,
    clearAllHidden: (() => { const b = document.querySelector('[data-jobs-clear-all]'); if (!b) return null; const r = b.getBoundingClientRect(); return b.hidden || r.width === 0 || getComputedStyle(b).display === 'none'; })(),
    firstKeyCols: (() => { const k = first ? first.querySelector('.rn-key') : null; if (!k) return null; return getComputedStyle(k).gridTemplateColumns; })()
  });
})()
"""


def read_state(cdp: CDP) -> dict:
    return json.loads(cdp.evaluate(MEASURE_JS))


def wait_cards(cdp: CDP, n=38, timeout=20.0) -> dict:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            last = read_state(cdp)
        except Exception:
            last = None
        if last and last.get("cards") == n:
            return last
        time.sleep(0.2)
    return last or {}


def list_cards(cdp: CDP) -> dict:
    data = json.loads(cdp.evaluate(r"""
    (() => {
      const cards = Array.from(document.querySelectorAll('.rn-job'));
      return JSON.stringify({
        count: cards.length,
        ids: cards.map(c => c.getAttribute('data-job-id')),
        titles: cards.map(c => ((c.querySelector('.rn-job-title') || {}).textContent || '').trim()),
        countText: ((document.querySelector('[data-jobs-count]') || {}).textContent || '').trim(),
        chips: Array.from(document.querySelectorAll('.rn-chip')).map(c => (c.textContent || '').trim()),
        activeText: ((document.querySelector('[data-jobs-active]') || {}).innerText || '').replace(/\s+/g, ' ').trim(),
        stateText: ((document.querySelector('[data-jobs-state]') || {}).innerText || '').replace(/\s+/g, ' ').trim(),
        stateHidden: (() => { const s = document.querySelector('[data-jobs-state]'); return s ? s.hidden : null; })(),
        overflow: document.documentElement.scrollWidth - window.innerWidth
      });
    })()
    """))
    return data


def clear_filters(cdp: CDP) -> None:
    cdp.evaluate(r"""(() => {
      const b = document.querySelector('[data-jobs-clear-all]');
      if (b && !b.hidden) b.click();
      const s = document.querySelector('[data-jobs-search]');
      if (s && s.value) { s.value = ''; s.dispatchEvent(new Event('input', {bubbles: true})); }
    })()""")
    time.sleep(0.35)


def click_el(cdp: CDP, expr_js: str) -> None:
    cdp.evaluate(expr_js)
    time.sleep(0.35)


def toggle_checkbox(cdp: CDP, group: str, value: str) -> None:
    click_el(cdp, """(() => { const el = document.querySelector('input[data-filter="%s"][value="%s"]');
      if (el) el.click(); })()""" % (group, value))


def set_state(cdp: CDP, code: str) -> None:
    click_el(cdp, """(() => { const s = document.querySelector('[data-filter-state]');
      if (!s) return; s.value = %s; s.dispatchEvent(new Event('change', {bubbles: true})); })()""" % json.dumps(code))


def set_search(cdp: CDP, q: str) -> None:
    click_el(cdp, """(() => { const s = document.querySelector('[data-jobs-search]');
      if (!s) return; s.value = %s; s.dispatchEvent(new Event('input', {bubbles: true})); })()""" % json.dumps(q))


def scroll_to_top(cdp: CDP) -> None:
    cdp.evaluate("window.scrollTo({top: 0, left: 0, behavior: 'instant'})")
    time.sleep(0.25)


def scroll_to_sel(cdp: CDP, selector: str, offset: float = -12) -> None:
    cdp.evaluate("""(() => { const el = document.querySelector(%s); if (!el) return;
      const top = el.getBoundingClientRect().top + window.scrollY + (%s);
      window.scrollTo({top: Math.max(0, top), left: 0, behavior: 'instant'}); })()""" % (json.dumps(selector), offset))
    time.sleep(0.25)


def main() -> int:
    SHOTS.mkdir(parents=True, exist_ok=True)
    PREVIEW.mkdir(parents=True, exist_ok=True)
    fresh_build(PREVIEW / "live", mode="live", data_dir=DATA_DIR)
    srv, th, base = start_srv(PREVIEW / "live", data_dir=DATA_DIR)
    out = {"generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "base": base, "cdp_port": CDP_PORT, "viewports": {}, "overflow": {}, "screenshots": {}, "filters": {}}
    taken = []

    def snap(cdp: CDP, name: str) -> None:
        p = SHOTS / name
        shot_png(cdp, p)
        taken.append(name)
        out["screenshots"][name] = {"bytes": p.stat().st_size}

    try:
        with ChromeSession(CDP_PORT):
            cdp = CDP(CDP_PORT)
            cdp.call("Network.enable")
            cdp.call("Page.bringToFront")

            # ---- Viewport measurements ----
            for name, vp in VIEWPORTS.items():
                cdp.set_viewport(vp)
                cdp.navigate(base + "/jobs/remote-rn/", "/jobs/remote-rn/")
                time.sleep(0.5)
                wait_cards(cdp, 38)
                scroll_to_top(cdp)
                m = read_state(cdp)
                ov = json.loads(cdp.evaluate(OVERFLOW_JS))
                out["viewports"][name] = m
                out["overflow"][name] = ov
                if name == "desktop":
                    snap(cdp, "after-desktop.png")
                elif name == "laptop":
                    snap(cdp, "after-laptop.png")
                elif name == "mobile":
                    snap(cdp, "after-mobile.png")
                    scroll_to_top(cdp)
                    cdp.evaluate("document.querySelector('[data-jobs-filter-toggle]').click()")
                    time.sleep(0.4)
                    open_m = read_state(cdp)
                    open_ov = json.loads(cdp.evaluate(OVERFLOW_JS))
                    out["viewports"]["mobile_filter_open"] = open_m
                    out["overflow"]["mobile_filter_open"] = open_ov
                    snap(cdp, "mobile-filter.png")
                elif name == "mobile-small":
                    snap(cdp, "after-mobile-small.png")

            # ---- Desktop filter interactions ----
            cdp.set_viewport(VIEWPORTS["desktop"])
            cdp.navigate(base + "/jobs/remote-rn/", "/jobs/remote-rn/")
            time.sleep(0.5)
            wait_cards(cdp, 38)
            scroll_to_top(cdp)
            initial = list_cards(cdp)
            out["filters"]["initial"] = initial
            # license option labels/counts
            out["filters"]["license_options"] = json.loads(cdp.evaluate(r"""
              JSON.stringify(Array.from(document.querySelectorAll('input[data-filter="license"]')).map(el => {
                const lab = el.closest('label'); return {value: el.value, text: (lab ? lab.textContent : '').replace(/\s+/g,' ').trim()};
              }))"""))

            # accepted
            toggle_checkbox(cdp, "license", "accepted")
            accepted = list_cards(cdp)
            out["filters"]["accepted"] = accepted
            out["filters"]["accepted_1676761"] = json.loads(cdp.evaluate("""(() => {
              const card = Array.from(document.querySelectorAll('.rn-job')).find(c => c.getAttribute('data-job-id') === '1676761');
              if (!card) return 'null';
              return JSON.stringify({found: true, text: card.innerText.replace(/\\s+/g,' ').trim().slice(0, 650)});
            })()"""))
            scroll_to_top(cdp)
            snap(cdp, "accepted-filter.png")
            # accepted + preferred combined (should still be 23, no duplicates)
            toggle_checkbox(cdp, "license", "preferred")
            out["filters"]["accepted_and_preferred"] = list_cards(cdp)
            clear_filters(cdp)

            # preferred only
            toggle_checkbox(cdp, "license", "preferred")
            preferred = list_cards(cdp)
            out["filters"]["preferred"] = preferred
            scroll_to_top(cdp)
            snap(cdp, "preferred-filter.png")
            # expand 1676761 (Centene) to show accepted + preferred independently
            cdp.evaluate("""(() => { const card = Array.from(document.querySelectorAll('.rn-job')).find(c => c.getAttribute('data-job-id') === '1676761');
              if (!card) return; const btn = card.querySelector('[data-job-toggle]'); if (btn) btn.click(); })()""")
            time.sleep(0.5)
            out["filters"]["preferred_expanded_1676761"] = json.loads(cdp.evaluate(r"""
              (() => { const card = Array.from(document.querySelectorAll('.rn-job')).find(c => c.getAttribute('data-job-id') === '1676761');
                if (!card) return 'null';
                const det = card.querySelector('[data-job-detail]');
                return JSON.stringify({
                  cardText: card.innerText.replace(/\s+/g,' ').trim().slice(0, 900),
                  cardLicense: (card.querySelector('.rn-job-license') || card.querySelector('.rn-key dd') || {}).innerText || '',
                  hasAccepted: /Compact license accepted|Compact accepted|accepted/i.test(card.innerText),
                  hasPreferredNote: /Compact preferred \(not required\)/.test(card.innerText),
                  hasUnclear: /Compact license unclear|unclear/i.test(card.innerText),
                  expanded: det ? !det.hidden : false,
                  detailText: det ? det.innerText.replace(/\s+/g,' ').trim().slice(0, 900) : '',
                  questions: det ? det.querySelectorAll('.rn-question').length : 0
                }); })()"""))
            scroll_to_sel(cdp, ".rn-job", -12)
            snap(cdp, "accepted-preferred-job.png")
            clear_filters(cdp)

            # unclear only (JR212506 stays unclear base, has preferred note)
            toggle_checkbox(cdp, "license", "unclear")
            unclear = list_cards(cdp)
            out["filters"]["unclear"] = unclear
            out["filters"]["unclear_jr212506"] = json.loads(cdp.evaluate("""(() => {
              const card = Array.from(document.querySelectorAll('.rn-job')).find(c => c.getAttribute('data-job-id') === 'JR212506');
              if (!card) return 'null';
              return JSON.stringify({text: card.innerText.replace(/\\s+/g,' ').trim().slice(0, 650),
                hasPreferredNote: /Compact preferred \\(not required\\)/.test(card.innerText)});
            })()"""))
            clear_filters(cdp)

            # residence state filter CA (must not include not_stated/unknown)
            set_state(cdp, "CA")
            ca = list_cards(cdp)
            out["filters"]["state_CA"] = ca
            scroll_to_top(cdp)
            snap(cdp, "residence-filter.png")
            clear_filters(cdp)

            # state AK: Oscar 8380048 excludes AK, must not appear
            set_state(cdp, "AK")
            ak = list_cards(cdp)
            out["filters"]["state_AK"] = ak
            clear_filters(cdp)

            # regional restriction: state WA, search Elevance -> JR212506 expanded with commuting note
            set_state(cdp, "WA")
            set_search(cdp, "Elevance")
            wa = list_cards(cdp)
            out["filters"]["state_WA_search_Elevance"] = wa
            cdp.evaluate("""(() => { const card = Array.from(document.querySelectorAll('.rn-job')).find(c => c.getAttribute('data-job-id') === 'JR212506');
              if (!card) return; const btn = card.querySelector('[data-job-toggle]'); if (btn) btn.click(); })()""")
            time.sleep(0.45)
            out["filters"]["regional_wa_detail"] = json.loads(cdp.evaluate("""(() => {
              const card = Array.from(document.querySelectorAll('.rn-job')).find(c => c.getAttribute('data-job-id') === 'JR212506');
              if (!card) return 'null';
              return JSON.stringify({cardText: card.innerText.replace(/\\s+/g,' ').trim().slice(0, 900),
                keyText: ((card.querySelector('.rn-key') || {}).innerText || '').replace(/\\s+/g,' ').trim()});
            })()"""))
            scroll_to_sel(cdp, ".rn-job", -12)
            snap(cdp, "regional-restriction.png")
            clear_filters(cdp)

            # combined filters: accepted + state TX + Central? use license accepted + state TX to be deterministic
            toggle_checkbox(cdp, "license", "accepted")
            set_state(cdp, "TX")
            combined = list_cards(cdp)
            out["filters"]["combined_accepted_TX"] = combined
            scroll_to_top(cdp)
            snap(cdp, "combined-filter.png")
            clear_filters(cdp)

            # job expanded (first job desktop)
            cdp.evaluate("""(() => { const card = document.querySelector('.rn-job');
              if (!card) return; const btn = card.querySelector('[data-job-toggle]'); if (btn) btn.click(); })()""")
            time.sleep(0.45)
            out["filters"]["expanded_first"] = json.loads(cdp.evaluate("""(() => {
              const card = document.querySelector('.rn-job');
              if (!card) return 'null';
              const det = card.querySelector('[data-job-detail]');
              return JSON.stringify({id: card.getAttribute('data-job-id'),
                expanded: det ? !det.hidden : false,
                detailHeadings: det ? Array.from(det.querySelectorAll('h4')).map(h => h.textContent.trim()) : [],
                detailText: det ? det.innerText.replace(/\\s+/g,' ').trim().slice(0, 1200) : ''});
            })()"""))
            scroll_to_sel(cdp, ".rn-job", -12)
            snap(cdp, "job-expanded.png")
            clear_filters(cdp)

            # empty results
            set_search(cdp, "zzzz-no-such-job-zzzz")
            empty = list_cards(cdp)
            out["filters"]["empty_search"] = empty
            scroll_to_top(cdp)
            snap(cdp, "empty-results.png")
            clear_filters(cdp)

            # after clear sanity
            out["filters"]["after_clear"] = list_cards(cdp)

            out["screenshots_taken"] = sorted(set(taken))
        out["ok"] = True
    except Exception as exc:  # noqa: BLE001
        out["ok"] = False
        out["error"] = repr(exc)
        raise
    finally:
        stop_srv(srv)
        (PREVIEW / "metrics.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"ok": out.get("ok"), "viewports": {k: {kk: v.get(kk) for kk in ("width", "height", "firstJobTop", "introHeight", "toolbarHeight", "filterHeight", "filterDisplay", "cards", "docScrollWidth", "innerWidth")} for k, v in out["viewports"].items() if isinstance(v, dict)}, "screenshots": out.get("screenshots_taken")}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
