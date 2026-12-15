# Compact Index

Verified official status of U.S. interstate professional licensure compacts.

Wave 1 covers six health-profession compacts across the 50 states and the District of Columbia:

| Slug | Compact | Official site |
|---|---|---|
| `nlc` | Nurse Licensure Compact | https://nursecompact.com/ |
| `psypact` | Psychology Interjurisdictional Compact | https://psypact.gov/ |
| `counseling` | Counseling Compact | https://counselingcompact.gov/ |
| `social-work` | Social Work Licensure Compact | https://swcompact.org/ |
| `pt` | Physical Therapy Compact | https://ptcompact.org/ |
| `imlc` | Interstate Medical Licensure Compact | https://imlcc.com/ |

The brand domain `https://compactindex.org` is a placeholder (`site_url_is_placeholder: true`) until the MVP is accepted.

## Data discipline

- **Official sources only.** Every state status, effective date, fee, and requirement comes from an official commission/state page fetched into `.tmp/raw/`. No third-party blogs, directories, Wikipedia, Reddit, or model memory are used as sources.
- **Strict four-state vocabulary.** Every compact-state record is exactly one of `active`, `implementing`, `pending_legislation`, or `not_member`.
- **No invented facts.** If an official page does not publish a field, the value is `null` and the checked URL and reason are recorded in `data/data-gaps.json`.
- **Verbatim quotes.** Every non-empty `verbatim_quote` in `data/*.json` must match the archived official text after whitespace normalization. `tools/verify_quotes.py` enforces 100% exact substring matches and exits non-zero on any mismatch.
- **No fabricated negative quotes.** `not_member` rows use `evidence_kind: "absence_from_official_list"` and quote an official member list, non-member list, or total count rather than a made-up statement that a state "refuses to join".
- **Territory accounting.** Counts outside the 51-jurisdiction matrix (for example Guam, the U.S. Virgin Islands, and CNMI) are listed in `territories_note` and `territory_members` so each compact's matrix counts reconcile with its official total.
- **Clean user-facing copy.** `note` and `summary` fields are English-only and contain no internal workflow terms or CJK characters.

## Layout

```text
data/
  site.json            site metadata and placeholder monetization config
  states.json          50 states + District of Columbia
  compacts.json        six compacts, fees, requirements, quotes, territory reconciliation
  compact-states.json  6 x 51 = 306 state-compact records
  changes.json         verified official milestones (at least 8)
  data-gaps.json       fields not published or access issues, with checked URLs
site/
  build.py             pure-Python static site builder (372 HTML pages)
  us_map.py            projected 50-state + DC geometry, callouts, mobile tile layout
  static/              site.css, checker.js, favicon.svg (copied into dist/assets/)
  dist/                generated site (ignored by Git)
tools/
  fetch_official.py    fetch + archive official text into .tmp/raw/ + manifest.json
  verify_quotes.py     offline / --live verbatim quote verifier
  test_data_gates.py   unittest hard gates, summary table, reverse-failure tests
  test_gates.py        HTML/SVG/table/SEO/content/export gates + reverse tests
  check_links.py       internal links, assets, anchors and external-link audit
  capture_screenshots.py  CDP 1440px + 390px screenshots and interaction audit
.tmp/raw/              local untracked archive (36 files + manifest.json)
.tmp/screenshots/      local untracked 12 PNG screenshots + report.json
```

## Run

Python 3.13 or newer is recommended.

```bash
python -m pip install curl_cffi beautifulsoup4 lxml pypdf websocket-client
python tools/fetch_official.py
python tools/verify_quotes.py
python tools/test_data_gates.py

# Task 02: build and verify the static site
python site/build.py
python tools/verify_quotes.py
python tools/test_data_gates.py
python tools/test_gates.py
python tools/check_links.py
python tools/capture_screenshots.py
```

The generated site in `site/dist/` is fully static. Serve it locally with any static server, for example:

```bash
python -m http.server 8000 --directory site/dist
```

Pages: home (1), compact library (1 + 6), state directory (1 + 51), state-compact records (306), checker, changes, pricing, dataset, method (5) and 404 — 372 HTML pages total. `sitemap.xml` lists the 371 canonical pages; `changes/feed.xml` is a valid Atom feed with 14 entries. Open-data exports live under `/assets/data/` (`compact-states.csv`, `compact-states.jsonl`, `compacts.json`, `checker.json`, `datapackage.json`) under CC BY 4.0.

### Screenshots and browser audit

`tools/capture_screenshots.py` starts a temporary local server for `site/dist/`, drives Chrome over CDP, captures full-page screenshots at 1440x900 and at 390x844 mobile emulation (deviceScaleFactor 2, mobile=true) for six key pages, checks horizontal overflow, exercises all six checker presets on the home and checker pages, and writes `.tmp/screenshots/report.json`. It uses a local Chrome/Edge instance and a dedicated Chrome profile under `.tmp/`; no Node.js is required.

### Live quote re-check

```bash
python tools/verify_quotes.py --live
```

`--live` refreshes `.tmp/raw/` from the official sites before re-verifying every quote. PSYPACT pages are protected by a Cloudflare challenge and its state map is an embedded Venngage infographic; the Social Work Compact map is an embedded Datawrapper dataset. `fetch_official.py` drives a local Chrome/Edge session over the DevTools Protocol (port 9222 by default; override with `COMPACT_CDP_PORT`). If Chrome is not already listening, the script launches it non-headlessly with an isolated profile under `.tmp/`.

### Notes on official sites

- `psypact.org` redirects to `psypact.gov`; the archived official domain is `psypact.gov`.
- `counselingcompact.org` redirects to `counselingcompact.gov`; the archived official domain is `counselingcompact.gov`.
- `imlcc.org` is not the Interstate Medical Licensure Compact Commission. The official site is `imlcc.com`; the IMLCC home page explicitly states it is not affiliated with `imlcc.org`.

## Artifacts

- `.tmp/raw/`, `.tmp/screenshots/` and `site/dist/` are ignored by Git but kept on disk for offline audit and independent review.
- `docs/HANDOFF-*.md` is intentionally ignored and not committed.
- This repository is local-only through Task 02. Do not push or deploy from this workspace without explicit approval.
