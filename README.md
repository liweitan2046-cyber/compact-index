# Compact Index

**Compact Index (compactindex.com)** publishes verified official status of U.S. interstate professional licensure compacts. Main site: [https://compactindex.com/](https://compactindex.com/).

Wave 1 covers six health-profession compacts across the 50 states and the District of Columbia:

| Slug | Compact | Official site |
|---|---|---|
| `nlc` | Nurse Licensure Compact | https://nursecompact.com/ |
| `psypact` | Psychology Interjurisdictional Compact | https://psypact.gov/ |
| `counseling` | Counseling Compact | https://counselingcompact.gov/ |
| `social-work` | Social Work Licensure Compact | https://swcompact.org/ |
| `pt` | Physical Therapy Compact | https://ptcompact.org/ |
| `imlc` | Interstate Medical Licensure Compact | https://imlcc.com/ |

The production domain is [https://compactindex.com](https://compactindex.com) (`site_url_is_placeholder: false`). The $39 one-time Playbook is sold through an external Creem checkout configured at build time; the public reference pages stay free.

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
  site.json            site metadata and configurable monetization setup
  states.json          50 states + District of Columbia
  compacts.json        six compacts, fees, requirements, quotes, territory reconciliation
  compact-states.json  6 x 51 = 306 state-compact records
  endorsements.json    26 verified state board licensing records for CA, NY, FL, IL, MA and TX
  changes.json         verified official milestones (at least 8)
  data-gaps.json       fields not published or access issues, with checked URLs
distribution/          CC BY 4.0 release templates (license, CITATION.cff, Zenodo, Hugging Face, Kaggle, checklist)
marketing/             wave1-search-carousel-scripts.md (5-search-flow TikTok/Reels/Shorts script pack)
site/
  build.py             pure-Python static site builder (375 HTML pages)
  us_map.py            projected 50-state + DC geometry, callouts, mobile tile layout
  static/              site.css, checker.js, favicon.svg (copied into dist/assets/)
  dist/                generated site (ignored by Git)
tools/
  fetch_official.py    fetch + archive official text into .tmp/raw/ + manifest.json
  verify_quotes.py     offline / --live verbatim quote verifier
  test_data_gates.py   unittest hard gates, summary table, reverse-failure tests, --ci mode
  test_gates.py        HTML/SVG/table/SEO/content/export/checkout/CI gates + reverse tests
  check_links.py       internal links, assets, anchors and external-link audit
  build_release_bundle.py  assemble the CC BY 4.0 release bundle + checksums + Zenodo zip
  test_release_gates.py    release metadata, checksums, bundle hygiene, marketing facts and reverse tests
  build_playbook_product.py  build the offline $39 Playbook digital deliverable + ZIP in .tmp/
  test_playbook_gates.py   playbook file/ZIP integrity, data coverage, hygiene and reverse tests
  capture_screenshots.py  CDP 1440px + 390px screenshots (7 pages, 14 PNGs) and audits
wrangler.toml          Cloudflare Pages project configuration
.github/workflows/deploy.yml  CI build, offline gates and guarded Pages deployment
.tmp/raw/              local untracked archive (65 files + manifest.json)
.tmp/screenshots/      local untracked 14 PNG screenshots + report.json
.tmp/release-v0.1.0/   local untracked CC BY 4.0 release bundle (root, zenodo/, huggingface/, kaggle/)
.tmp/playbook-v0.1.0/  local untracked $39 Playbook digital deliverable (HTML, 2 CSV, README, ZIP)
```

## Run

Python 3.13 or newer is recommended.

```bash
python -m pip install curl_cffi beautifulsoup4 lxml pypdf websocket-client
python tools/fetch_official.py
python tools/verify_quotes.py
python tools/test_data_gates.py

# Task 02/03: build and verify the static site
python site/build.py
python tools/verify_quotes.py
python tools/test_data_gates.py
python tools/test_data_gates.py --ci
python tools/test_gates.py
python tools/check_links.py
python tools/capture_screenshots.py

# Task 04: assemble and verify the CC BY 4.0 release bundle
python site/build.py
python tools/build_release_bundle.py
python tools/verify_quotes.py
python tools/test_data_gates.py
python tools/test_data_gates.py --ci
python tools/test_gates.py
python tools/test_release_gates.py
python tools/check_links.py

# Task 05: /terms/ policy page + $39 Playbook digital deliverable
python tools/build_playbook_product.py
python tools/test_playbook_gates.py
```

The generated site in `site/dist/` is fully static. Serve it locally with any static server, for example:

```bash
python -m http.server 8000 --directory site/dist
```

Pages: home (1), compact library (1 + 6), state directory (1 + 51), state-compact records (306), checker, changes, pricing, California RN guide, dataset, method, terms, brandpack (8) and 404 — 375 HTML pages total. `sitemap.xml` lists the 374 canonical pages with per-page `lastmod` derived from the verification dates of the records each page depends on; `changes/feed.xml` is a valid Atom feed with 14 entries. Open-data exports live under `/assets/data/` (`compact-states.csv`, `compact-states.jsonl`, `compacts.json`, `checker.json`, `endorsements.csv`, `endorsements.json`, `datapackage.json`) under CC BY 4.0.

### Screenshots and browser audit

`tools/capture_screenshots.py` starts a temporary local server for `site/dist/`, drives Chrome over CDP, captures full-page screenshots at 1440x900 and at 390x844 mobile emulation (deviceScaleFactor 2, mobile=true) for seven key pages (including `/pricing/`), checks horizontal overflow, exercises all six checker presets plus the IMLC non-SPL DOM scenarios on the home and checker pages, checks Pending legend and bar computed colors, and writes `.tmp/screenshots/report.json`. It uses a local Chrome/Edge instance and a dedicated Chrome profile under `.tmp/`; no Node.js is required.

### Live quote re-check

```bash
python tools/verify_quotes.py --live
```

`--live` refreshes `.tmp/raw/` from the official sites before re-verifying every quote. PSYPACT pages are protected by a Cloudflare challenge and its state map is an embedded Venngage infographic; the Social Work Compact map is an embedded Datawrapper dataset. `fetch_official.py` drives a local Chrome/Edge session over the DevTools Protocol (port 9222 by default; override with `COMPACT_CDP_PORT`). If Chrome is not already listening, the script launches it non-headlessly with an isolated profile under `.tmp/`.

### Notes on official sites

- `psypact.org` redirects to `psypact.gov`; the archived official domain is `psypact.gov`.
- `counselingcompact.org` redirects to `counselingcompact.gov`; the archived official domain is `counselingcompact.gov`.
- `imlcc.org` is not the Interstate Medical Licensure Compact Commission. The official site is `imlcc.com`; the IMLCC home page explicitly states it is not affiliated with `imlcc.org`.

## State board licensing records (CA, NY, FL, IL, MA, TX)

`data/endorsements.json` holds exactly 26 verified state board licensing records: 25 endorsement or single-state application routes in California (6), New York (6), Florida (3), Illinois (4) and Massachusetts (6), plus the Texas LPC counseling record (1), whose `route_type` is `independent_application_no_endorsement` because the Texas BHEC page states that Texas does not offer licensure by endorsement for LPCs. Each record includes the official state licensing board name and homepage, the official application or fee page URL, a verified application fee (or `null` with a plain-English `fee_note` when no single fee is published), a fingerprint or background-check note, a short practitioner summary, and an exact archived official excerpt. Records whose fees come from a separate official fee page also carry `fee_evidence`.

All state board sources are archived into `.tmp/raw/endorse_*.txt` and registered in `.tmp/raw/manifest.json`; `tools/verify_quotes.py` verifies every endorsement excerpt against the archive, and `tools/test_data_gates.py` enforces the exact 26-pair matrix, official state-domain whitelist, schema, language rules and reverse-failure checks. The public cleaned exports are `site/dist/assets/data/endorsements.csv` and `endorsements.json` (internal archive fields are removed). These records render on the 26 detail pages, the six state profile pages (CA, NY, FL, IL, MA and TX) as static tables, and in the `/pricing/` live sample card for TX -> CA Nursing. Unverified non-member pages use a neutral Independent State Licensing Requirements template instead of asserting an endorsement route.

## Configurable checkout links

`data/site.json` sets `status: "live_external_checkout"` and `mode: "configurable_checkout"` with `checkout_url: null` and `inquiry_url: null` in the repository default; no payment form is rendered anywhere. During `python site/build.py`, these optional environment variables inject external `https://` links:

- `COMPACT_CHECKOUT_PLAYBOOK_URL` — $39 State-to-State Licensure Playbook checkout URL
- `COMPACT_B2B_INQUIRY_URL` — B2B data feed inquiry URL

Only absolute `https://` URLs with a host and no embedded credentials are accepted; `http://`, `javascript:` and malformed values are ignored and the build falls back to disabled preview buttons labelled “Checkout opens soon”. When configured (as in production), `/pricing/`, `/guides/california-rn-endorsement/` and site CTA buttons render external links with `target="_blank" rel="noopener"`.

## California RN endorsement guide

`/guides/california-rn-endorsement/` is a free five-step checklist for registered nurses licensed in another state who need California licensure by endorsement. Every fee, requirement and quote comes from the verified California BRN record in `data/endorsements.json` ($350 application fee, $49 manual fingerprint card fee only for hard cards, Live Scan fees paid at the site), and the page links to the official BRN application and fee pages.

## Cloudflare Pages CI deployment

`wrangler.toml` sets `name = "compact-index"`, `compatibility_date = "2026-12-15"` and `pages_build_output_dir = "site/dist"`. `.github/workflows/deploy.yml` runs on pushes to `main` and on manual `workflow_dispatch`:

1. `build-and-verify` checks out the repo, installs Python 3.13 and lightweight fetch dependencies, runs `python site/build.py`, then `python tools/test_data_gates.py --ci`, `python tools/test_gates.py` and `python tools/check_links.py`, and uploads `site/dist` as an artifact.
2. `deploy-pages` runs only when `needs.build-and-verify.outputs.deploy_ready == 'true'` (both Cloudflare secrets are configured) and `github.ref == 'refs/heads/main'`. It downloads the built artifact and runs `cloudflare/wrangler-action@v3` with `pages deploy site/dist --project-name=compact-index`, authenticated only through `secrets.CLOUDFLARE_API_TOKEN` and `secrets.CLOUDFLARE_ACCOUNT_ID`. The three optional checkout variables are passed through from repository `vars` or `secrets`.

Configure repository secrets `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` (and optionally repository variables or secrets for the three checkout URLs) in GitHub before enabling automatic deployment. No credentials are stored in the repository, and Task 03 does not trigger any push or deployment.

## CC BY 4.0 release bundle (GitHub Release, Zenodo, Hugging Face, Kaggle)

`python tools/build_release_bundle.py` reads the six cleaned exports from `site/dist/assets/data/` (`compact-states.csv`, `compact-states.jsonl`, `compacts.json`, `endorsements.csv`, `endorsements.json`, `datapackage.json`) plus the templates in `distribution/`, and assembles a local upload-ready bundle in `.tmp/release-v0.1.0/`:

- root: six data files, `LICENSE-CC-BY-4.0.txt`, `CITATION.cff`, `README.md`, `SHA256SUMS.txt`
- `zenodo/`: `zenodo.json` and `compact-index-dataset-v0.1.0.zip`
- `huggingface/`: Dataset Card `README.md`, six data files, license
- `kaggle/`: `dataset-metadata.json`, six data files, license

The script verifies the 306 state-compact rows, 26 state board rows and 6 compact profiles, checks every SHA-256 entry and rejects CJK or internal workflow tokens in public copy. Nothing is uploaded automatically. Step-by-step manual publishing instructions (GitHub Release -> Zenodo DOI -> Hugging Face -> Kaggle) are in `distribution/PUBLISHING-CHECKLIST.md`.

## Terms, privacy, refunds and the $39 Playbook product

`/terms/` holds four Creem / Merchant-of-Record review sections: Terms of Use & Independent Reference Disclaimer, Privacy Policy (static site, no accounts, cookie-free Cloudflare Web Analytics, checkout hosted externally), Digital Products & Refund Policy (14-day refunds for the $39 one-time Playbook, written agreement for B2B), and Contact & Support. The footer and `/pricing/` link to `/terms/` and show only `support@compactindex.com`.

`python tools/build_playbook_product.py` reads `data/*.json` read-only and writes an upload-ready digital product bundle to `.tmp/playbook-v0.1.0/` (git-ignored): a fully self-contained offline HTML Playbook with print styles, 25-row endorsement worksheets CSV, 306-row six-compact matrix CSV, a `README-START-HERE.txt`, and a `Compact-Index-Playbook-v0.1.0.zip` for direct Creem digital delivery. `python tools/test_playbook_gates.py` verifies file/ZIP integrity, data coverage, clean-field CSVs, public-text hygiene and a reverse-failure test. Nothing is uploaded automatically.

## Configurable entity links (Organization / Dataset sameAs and DOI)

`data/site.json` has an `entity_links` block with `same_as: []`, `doi: null`, `same_as_env: "COMPACT_SAME_AS_URLS"` and `doi_env: "COMPACT_DATASET_DOI_URL"`. During `python site/build.py`:

- `COMPACT_SAME_AS_URLS` (comma-separated) or `entity_links.same_as` supplies verified archive URLs (GitHub Release, Zenodo, Hugging Face, Kaggle). Only absolute `https://` URLs with a hostname and no credentials are accepted; `http://`, `javascript:` and impostor domains such as imlcc.org are rejected. Valid URLs are de-duplicated in order and written to the homepage `Organization` JSON-LD `sameAs` and the `/dataset/` `Dataset` JSON-LD `sameAs`.
- `COMPACT_DATASET_DOI_URL` or `entity_links.doi` (or a valid `https://doi.org/...` item already present in `sameAs`) sets the `Dataset` JSON-LD `identifier` as a `PropertyValue` with `propertyID: "DOI"` and renders a formal citation block on `/dataset/`.
- With nothing configured (the default local build), no empty `sameAs` array, placeholder link or fake DOI is emitted; `/dataset/` shows "Open dataset release bundle v0.1.0 ready for Zenodo DOI, Hugging Face, and Kaggle distribution."

`.github/workflows/deploy.yml` passes both variables through from repository variables or secrets, builds the release bundle, and runs `python tools/test_release_gates.py` in `build-and-verify`.

## Wave 1 search-flow scripts

`marketing/wave1-search-carousel-scripts.md` contains five U.S.-English TikTok / Instagram Reels / YouTube Shorts carousel scripts for the highest-intent Wave 1 state-pair queries (NLC California, PSYPACT New York, Counseling Compact, Social Work Compact, and IMLC with Hawaii/Vermont non-SPL). Every count, fee and date is grounded in `data/*.json`; `tools/test_release_gates.py` checks the scripts against the data files. Bilingual operations notes (Chinese) appear only in the final section.

## Artifacts

- `.tmp/raw/`, `.tmp/screenshots/` and `site/dist/` are ignored by Git but kept on disk for offline audit and independent review.
- `docs/HANDOFF-*.md` is intentionally ignored and not committed.
- This repository is local-only through Task 02. Do not push or deploy from this workspace without explicit approval.
