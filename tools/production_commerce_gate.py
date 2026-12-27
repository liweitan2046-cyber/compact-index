#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Production release commerce gate (M4.1).

Ordinary development builds may degrade safely to a disabled purchase button
when no checkout URL is configured. A **production release build** must never
do that: this gate fails the build when the approved $39 Playbook checkout is
missing, invalid, disabled, swapped for another product, or when a legacy
$19/Alerts offer leaks in.

Approved public product (shown on the live production pricing page and stored
as the GitHub Actions variable COMPACT_CHECKOUT_PLAYBOOK_URL):
    https://creem.io/product/prod_5NCAGEFewuqcDvPIQoaggp

Usage:
    python tools/production_commerce_gate.py --release-config
    python tools/production_commerce_gate.py site/dist
Exit code 0 = pass, 1 = gate failure, 2 = usage error.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
SITE_CFG = ROOT / "data" / "site.json"

SITE_URL = "https://compactindex.com"
APPROVED_PLAYBOOK_URL = "https://creem.io/product/prod_5NCAGEFewuqcDvPIQoaggp"
APPROVED_PLAYBOOK_PRODUCT_ID = "prod_5NCAGEFewuqcDvPIQoaggp"
EXPECTED_PRICE_USD = 39
EXPECTED_BILLING = "one-time"

# M5.2: approved production release jobs modes are off, sample and live.
# "examples" is a local-only alias and any other value stays rejected.
RELEASE_MODES = ("off", "sample", "live")

# Cloudflare Pages Functions route contract (_routes.json), single source of
# truth shared by site/build.py, tools/build_m52_preview.py and this gate.
# Only the exact same-origin jobs API path may invoke a Function, and only in
# live mode. In off/sample the file must still be schema-valid (Pages requires
# at least one include rule), so it includes a reserved placeholder path that
# never matches the API: requests to /api/jobs/remote-rn fall through to static
# assets and return the real 404 instead of invoking the Function (503).
JOBS_ROLE_PATHS = (
    "/jobs/remote-rn/utilization-review/",
    "/jobs/remote-rn/case-management/",
    "/jobs/remote-rn/triage/",
)
JOBS_PAGE_PATHS = ("/jobs/remote-rn/",) + JOBS_ROLE_PATHS
# Wave 2 Plan B: the live route contract keeps the five list/API routes and
# adds the single-job detail catch-all plus the dynamic jobs sitemap.
JOBS_DETAIL_PATH = "/jobs/remote-rn/job/*"
JOBS_SITEMAP_PATH = "/jobs/remote-rn/sitemap.xml"
ROUTES_LIVE_INCLUDE = [
    "/api/jobs/remote-rn",
    "/jobs/remote-rn/",
    *JOBS_ROLE_PATHS,
    JOBS_DETAIL_PATH,
    JOBS_SITEMAP_PATH,
]
ROUTES_DISABLED_INCLUDE = ["/__jobs-api-disabled__"]
ROUTES_API_PATH = "/api/jobs/remote-rn"

# Sprint 2B / Wave 2: functions/ may contain only these explicit entry files
# (no shared helper modules, no _middleware.* — Wrangler exposes every .js
# under functions/ as a public route).
EXPECTED_FUNCTIONS_JS = frozenset({
    "api/jobs/remote-rn.js",
    "jobs/remote-rn/index.js",
    "jobs/remote-rn/utilization-review/index.js",
    "jobs/remote-rn/case-management/index.js",
    "jobs/remote-rn/triage/index.js",
    "jobs/remote-rn/job/[[slug]].js",
    "jobs/remote-rn/sitemap.xml.js",
})


def routes_config(mode: str) -> dict:
    """Return the canonical _routes.json document for a jobs mode."""
    include = list(ROUTES_LIVE_INCLUDE) if str(mode) == "live" else list(ROUTES_DISABLED_INCLUDE)
    return {"version": 1, "include": include, "exclude": []}


def route_intercepts_api(routes: object) -> bool:
    """True when a _routes.json document could route the jobs API to a Function."""
    if not isinstance(routes, dict):
        return True
    include = routes.get("include")
    exclude = routes.get("exclude") if isinstance(routes.get("exclude"), list) else []
    if not isinstance(include, list):
        return True
    for rule in include:
        if not isinstance(rule, str):
            return True
        if rule in ("/*", ROUTES_API_PATH) or rule.startswith("/api/") or rule.startswith("/api/jobs"):
            return False if rule in exclude else True
    return False

DISABLED_MARKERS = (
    "Purchase temporarily unavailable",
    "Purchase link temporarily unavailable in this build",
    "Purchase link unavailable in this build",
    "Not in this build.",
    "no checkout link is configured",
    "Purchase link unavailable",
)
FORBIDDEN_PATTERNS = (
    (r"\$19(?!\d)", "unexpected $19 price text"),
    (r"test-m4|checkout\.example|sandbox|mock.?checkout", "test/mock checkout marker"),
    (r"Subscribe to Alerts|Buy (?:Compact )?Change Alerts", "legacy Alerts purchase entry"),
)


def _valid_https(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw or any(ch.isspace() for ch in raw):
        return None
    parsed = urlparse(raw)
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        return None
    if parsed.username or parsed.password:
        return None
    return raw


def _resolve(env: dict, env_name: str, config_value: object) -> tuple[str | None, bool]:
    """Mirror build.py: non-empty env overrides config; invalid env -> None."""
    raw = env.get(env_name)
    if raw is not None and str(raw).strip():
        return _valid_https(raw), True
    return _valid_https(config_value), False


def check_release_config(site_cfg: dict, env: dict | None = None) -> list[str]:
    """Validate commerce configuration before a production release build."""
    env = os.environ if env is None else env
    errors: list[str] = []
    mon = site_cfg.get("monetization") if isinstance(site_cfg.get("monetization"), dict) else {}
    products = {p.get("id"): p for p in (mon.get("paid_products") or []) if isinstance(p, dict)}
    products_list = [p for p in (mon.get("paid_products") or []) if isinstance(p, dict)]

    playbook = products.get("state-to-state-playbook")
    playbook_url = None
    if not isinstance(playbook, dict):
        errors.append("site.json monetization.paid_products is missing state-to-state-playbook")
    else:
        if playbook.get("price_usd") != EXPECTED_PRICE_USD:
            errors.append(f"playbook price must be ${EXPECTED_PRICE_USD}, got {playbook.get('price_usd')!r}")
        if playbook.get("billing") != EXPECTED_BILLING:
            errors.append(f"playbook billing must be {EXPECTED_BILLING!r}, got {playbook.get('billing')!r}")
        if playbook.get("status") != "live":
            errors.append(f"playbook status must be 'live', got {playbook.get('status')!r}")
        playbook_url, _from_env = _resolve(env, "COMPACT_CHECKOUT_PLAYBOOK_URL", playbook.get("checkout_url"))

    if playbook_url is None:
        errors.append("COMPACT_CHECKOUT_PLAYBOOK_URL is missing or not a valid https URL; production release would disable the $39 purchase button")
    elif playbook_url != APPROVED_PLAYBOOK_URL:
        parsed = urlparse(playbook_url)
        errors.append(
            f"playbook checkout URL is not the approved $39 product: {parsed.scheme}://{parsed.netloc}{parsed.path} "
            f"(expected {APPROVED_PLAYBOOK_URL})"
        )

    for prod in products_list:
        if prod.get("price_usd") == 19:
            errors.append(f"$19 product present in site.json: {prod.get('id')!r}")
        if prod.get("id") == "state-to-state-playbook" and prod.get("checkout_url"):
            cfg_pb = _valid_https(prod.get("checkout_url"))
            if cfg_pb != APPROVED_PLAYBOOK_URL:
                errors.append("site.json playbook checkout_url is not the approved product URL")

    alerts = products.get("compact-change-alerts")
    if isinstance(alerts, dict):
        if alerts.get("status") != "not_offered_at_launch":
            errors.append(f"legacy change-alerts status must stay not_offered_at_launch, got {alerts.get('status')!r}")
        if alerts.get("checkout_url"):
            errors.append("legacy change-alerts checkout_url must stay empty")

    env_alerts = env.get("COMPACT_CHECKOUT_ALERTS_URL")
    if env_alerts is not None and str(env_alerts).strip():
        errors.append("COMPACT_CHECKOUT_ALERTS_URL is set in a production release build; legacy Alerts checkout must not be configured")

    # Optional B2B inquiry URL: allowed to be absent, but if set it must be https.
    b2b = mon.get("b2b_data") if isinstance(mon.get("b2b_data"), dict) else {}
    b2b_url, _ = _resolve(env, "COMPACT_B2B_INQUIRY_URL", b2b.get("inquiry_url"))
    raw_b2b = env.get("COMPACT_B2B_INQUIRY_URL")
    if raw_b2b is not None and str(raw_b2b).strip() and b2b_url is None:
        errors.append("COMPACT_B2B_INQUIRY_URL is set but is not a valid https URL")
    if b2b_url is not None and b2b_url != _valid_https(b2b.get("inquiry_url")) and raw_b2b is None:
        errors.append("site.json b2b inquiry_url is not a valid https URL")
    return errors


def _strip_scripts_styles(html: str) -> str:
    html = re.sub(r"<script.*?</script>", " ", html, flags=re.S | re.I)
    html = re.sub(r"<style.*?</style>", " ", html, flags=re.S | re.I)
    return html


def check_release_dist(dist: Path, approved_url: str = APPROVED_PLAYBOOK_URL) -> dict:
    """Validate the built production output for commerce release safety."""
    errors: list[str] = []
    stats: dict = {"dist": str(dist), "html_files": 0, "playbook_links": 0, "checked_files": 0}
    dist = Path(dist)
    pricing = dist / "pricing" / "index.html"
    home = dist / "index.html"
    if not pricing.is_file():
        errors.append("pricing/index.html missing from build output")
    if not home.is_file():
        errors.append("index.html missing from build output")

    html_files = sorted(dist.rglob("*.html")) if dist.is_dir() else []
    stats["html_files"] = len(html_files)
    if not html_files:
        errors.append("no HTML files found in build output")

    approved_links = 0
    for f in html_files:
        try:
            raw = f.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            errors.append(f"{f.name}: unreadable ({exc})")
            continue
        stats["checked_files"] += 1
        rel = f.relative_to(dist).as_posix()
        for marker in DISABLED_MARKERS:
            if marker in raw:
                errors.append(f"{rel}: purchase-disabled fallback text present: {marker!r}")
        for pattern, label in FORBIDDEN_PATTERNS:
            m = re.search(pattern, raw, flags=re.I | re.S)
            if m:
                errors.append(f"{rel}: {label}: {m.group(0)[:80]!r}")
        for href in re.findall(r'href="([^"]+)"', raw):
            low = href.lower()
            if "creem.io" in low or "/product/prod_" in low:
                if href != approved_url:
                    errors.append(f"{rel}: non-approved checkout link {href!r}")
                else:
                    approved_links += 1
        if 'class="btn btn-disabled"' in raw and rel in ("index.html", "pricing/index.html"):
            errors.append(f"{rel}: disabled button present in release build")

    stats["playbook_links"] = approved_links
    if pricing.is_file():
        phtml = pricing.read_text(encoding="utf-8", errors="replace")
        if f'href="{approved_url}"' not in phtml:
            errors.append("pricing/index.html does not link to the approved $39 checkout URL")
        if "$39" not in phtml:
            errors.append("pricing/index.html missing $39 price")
        if "one-time" not in phtml.lower():
            errors.append("pricing/index.html missing one-time billing statement")
    if home.is_file():
        hhtml = home.read_text(encoding="utf-8", errors="replace")
        if f'href="{approved_url}"' not in hhtml:
            errors.append("index.html does not link to the approved $39 checkout URL")
    if approved_links < 2:
        errors.append(f"expected at least 2 approved checkout links (home + pricing), found {approved_links}")
    return {"ok": not errors, "errors": errors, "stats": stats}


def resolve_production_jobs_mode(raw: object) -> tuple[str | None, str | None]:
    """Resolve COMPACT_JOBS_MODE for a production release (M5.2).

    Unset/empty -> off. "off", "sample" and "live" are the approved release
    modes. "examples" (local-only alias) and any other value fail with an
    explicit reason; the workflow must not build or deploy in those cases.
    This guard is deliberately stricter than the dev resolver in build.py
    (which falls back to off and accepts local aliases).
    """
    if raw is None or not str(raw).strip():
        return "off", None
    value = str(raw).strip().lower()
    if value in RELEASE_MODES:
        return value, None
    if value == "examples":
        return None, (
            "jobs mode 'examples' is a local-only alias and is not approved for production releases; "
            "set COMPACT_JOBS_MODE=sample explicitly (or leave it unset for off)."
        )
    return None, (
        f"unapproved jobs mode {str(raw).strip()!r} for production release; "
        "production allows only 'off', 'sample' or 'live' (unset = off)."
    )


def _truthy(value: object) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def check_release_mode(dist: Path, mode: str, env: dict | None = None) -> list[str]:
    """Validate that a production release build matches its jobs mode contract.

    M5.2: all three modes (off / sample / live) are approved for production
    releases under COMPACT_PRODUCTION_RELEASE=1. Each mode must carry the
    matching Cloudflare Pages _routes.json so Functions can only ever be
    reached by /api/jobs/remote-rn in live mode.
    """
    errors: list[str] = []
    env = os.environ if env is None else env
    dist = Path(dist)
    mode = str(mode or "off")
    if mode not in RELEASE_MODES:
        return [f"unknown jobs mode for release build: {mode!r}"]
    sitemap_path = dist / "sitemap.xml"
    home_path = dist / "index.html"
    jobs_path = dist / "jobs" / "remote-rn" / "index.html"
    headers_path = dist / "_headers"
    routes_path = dist / "_routes.json"
    if not sitemap_path.is_file() or not home_path.is_file():
        return ["build output missing sitemap.xml or index.html"]
    sitemap = sitemap_path.read_text(encoding="utf-8")
    locs = re.findall(r"<loc>(.*?)</loc>", sitemap)
    expected_locs = 380 if mode == "off" else 384
    if len(locs) != expected_locs:
        errors.append(f"sitemap must contain {expected_locs} URLs, found {len(locs)}")
    if len(set(locs)) != len(locs):
        errors.append("sitemap URLs must be unique")
    if mode == "off" and any("/jobs/" in loc for loc in locs):
        errors.append("sitemap must not include /jobs/ URLs in off mode")
    if mode != "off" and not any(loc.endswith("/jobs/remote-rn/") for loc in locs):
        errors.append("sitemap must include /jobs/remote-rn/ in sample/live mode")
    if mode != "off":
        for page_route in JOBS_PAGE_PATHS:
            if SITE_URL + page_route not in locs:
                errors.append(f"sitemap must include {page_route} in sample/live mode")
    home = home_path.read_text(encoding="utf-8")
    if re.search(r'<meta name="robots" content="[^"]*noindex', home):
        errors.append("index.html must not be noindex in a production release build")
    if headers_path.is_file():
        headers_text = headers_path.read_text(encoding="utf-8")
        first_block = headers_text.split("\n\n")[0]
        if re.search(r"X-Robots-Tag:\s*noindex", first_block, flags=re.I):
            errors.append("_headers global /* rule must not inject sitewide noindex in production")
        if re.search(r"X-Preview-Environment|X-Preview-Isolation", headers_text, flags=re.I):
            errors.append("_headers must not contain preview isolation headers in a production release build")
    else:
        errors.append("build output missing _headers")
    # --- M5.2 Cloudflare Pages Functions route contract (_routes.json) ---
    expected_routes = routes_config(mode)
    routes = None
    if not routes_path.is_file():
        errors.append(f"jobs.mode={mode} release build is missing _routes.json")
    else:
        try:
            routes = json.loads(routes_path.read_text(encoding="utf-8"))
        except (ValueError, OSError) as exc:
            errors.append(f"_routes.json is not valid JSON: {exc}")
    if routes is not None:
        if not isinstance(routes, dict) or routes.get("version") != 1:
            errors.append(f"_routes.json must be a version 1 object, got {routes!r}")
        elif routes != expected_routes:
            if mode == "live":
                errors.append(
                    f"live _routes.json must be exactly {expected_routes!r} (approved live jobs routes only), got {routes!r}"
                )
            elif route_intercepts_api(routes):
                errors.append(
                    f"jobs.mode={mode} _routes.json must not route /api/jobs/remote-rn to a Function (API must return static 404), got {routes!r}"
                )
            else:
                errors.append(f"_routes.json does not match the {mode} mode contract: expected {expected_routes!r}, got {routes!r}")
    home_link = 'href="/jobs/remote-rn/"' in home
    if mode == "off":
        for page_route in JOBS_PAGE_PATHS:
            if (dist / page_route.strip("/") / "index.html").is_file():
                errors.append(f"jobs.mode=off build must not contain {page_route}")
        if home_link:
            errors.append("jobs.mode=off build must not link to /jobs/remote-rn/")
        return errors
    if not jobs_path.is_file():
        errors.append(f"jobs.mode={mode} build is missing /jobs/remote-rn/")
        return errors
    # All four jobs pages (hub + three role subpages) must exist, be indexable
    # and free of FAQPage schema in sample/live modes.
    jobs_html = {}
    for page_route in JOBS_PAGE_PATHS:
        page_file = dist / page_route.strip("/") / "index.html"
        if not page_file.is_file():
            errors.append(f"jobs.mode={mode} build is missing {page_route}")
            continue
        page_html = page_file.read_text(encoding="utf-8")
        jobs_html[page_route] = page_html
        if '<meta name="robots" content="noindex' in page_html:
            errors.append(f"{page_route} must be indexable (no meta robots noindex)")
        if "FAQPage" in page_html:
            errors.append(f"{page_route} must not contain FAQPage schema")
        if page_route != "/jobs/remote-rn/":
            role_slug = page_route.rstrip("/").rsplit("/", 1)[-1]
            role_map = {
                "utilization-review": "utilization_review",
                "case-management": "case_management",
                "triage": "telephone_triage",
            }
            role_family = role_map.get(role_slug, "")
            if role_family and f'data-jobs-role-lock="{role_family}"' not in page_html:
                errors.append(f"{page_route} missing data-jobs-role-lock={role_family}")
    jobs = jobs_html.get("/jobs/remote-rn/", "")
    if not jobs:
        return errors
    if not home_link:
        errors.append("home page must include the /jobs/remote-rn/ entry for sample/live release builds")
    if mode == "sample":
        if 'data-jobs-mode="sample"' not in home:
            errors.append("sample release build home page missing data-jobs-mode=sample")
        for phrase in ("Historical research examples, not live openings", "does not guarantee", "may have closed", "Research example"):
            if phrase not in jobs:
                errors.append(f"sample jobs page missing required research-example phrase: {phrase!r}")
        if "/api/jobs/remote-rn" in jobs or "data-jobs-api" in jobs:
            errors.append("sample jobs page must not reference the live jobs API")
        for jobs_path, page_html in jobs_html.items():
            if "/api/jobs/remote-rn" in page_html or "data-jobs-api" in page_html:
                errors.append(f"sample jobs page must not reference the live jobs API: {jobs_path}")
    elif mode == "live":
        if 'data-jobs-mode="live"' not in home:
            errors.append("live release build home page missing data-jobs-mode=live")
        for jobs_path, page_html in jobs_html.items():
            if "data-jobs-data" in page_html:
                errors.append(f"live jobs page must not embed job data in static HTML: {jobs_path}")
            if 'class="rn-job"' in page_html:
                errors.append(f"live jobs page must not contain static rn-job cards: {jobs_path}")
            if 'data-jobs-api="/api/jobs/remote-rn"' not in page_html:
                errors.append(f"live jobs page missing live API container: {jobs_path}")
        # The live Functions themselves must exist in the repo and no global
        # middleware / extra helper module may exist alongside them.
        fn_dir = ROOT / "functions"
        if fn_dir.is_dir():
            if any(fn_dir.rglob("_middleware.*")):
                errors.append("functions/_middleware.* is forbidden: no global middleware may intercept all routes")
            actual_js = sorted(
                p.relative_to(fn_dir).as_posix()
                for p in fn_dir.rglob("*")
                if p.is_file() and p.suffix.lower() in (".js", ".ts")
            )
            if set(actual_js) != set(EXPECTED_FUNCTIONS_JS) or len(actual_js) != len(EXPECTED_FUNCTIONS_JS):
                errors.append(
                    "functions/ must contain exactly the seven approved .js entry files "
                    f"(no _middleware, no shared helper modules); found {actual_js}"
                )
        else:
            errors.append("functions/ directory missing")
        edge_render = ROOT / "tools" / "jobs" / "edge_render.js"
        if not edge_render.is_file():
            errors.append("tools/jobs/edge_render.js missing (shared edge module must live outside functions/)")
        if (fn_dir / "edge_render.js").exists() or (fn_dir / "jobs" / "edge_render.js").exists():
            errors.append("edge_render.js must not live inside functions/")
    return errors


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Production release commerce and jobs-mode gate")
    ap.add_argument("dist", nargs="?", help="Built dist directory to verify")
    ap.add_argument("--release-config", action="store_true", help="Only validate commerce config (site.json + env)")
    ap.add_argument("--production-mode", action="store_true", help="Validate COMPACT_JOBS_MODE for phase-one production release; prints resolved mode")
    args = ap.parse_args(argv)
    if args.production_mode:
        mode, error = resolve_production_jobs_mode(os.environ.get("COMPACT_JOBS_MODE"))
        if error:
            print("PRODUCTION RELEASE MODE GATE FAILED: " + error, file=sys.stderr)
            return 1
        print(mode)
        return 0
    if args.release_config:
        cfg = json.loads(SITE_CFG.read_text(encoding="utf-8"))
        errors = check_release_config(cfg, os.environ)
        if errors:
            print("RELEASE COMMERCE CONFIG GATE FAILED:")
            for e in errors:
                print(" - " + e)
            return 1
        print("RELEASE COMMERCE CONFIG GATE PASS: approved $39 Playbook checkout configured")
        return 0
    if not args.dist:
        ap.print_usage(sys.stderr)
        return 2
    dist = Path(args.dist)
    result = check_release_dist(dist)
    errors = list(result["errors"])
    mode_env = os.environ.get("COMPACT_JOBS_MODE")
    if mode_env is not None and str(mode_env).strip() != "":
        raw_mode = str(mode_env).strip().lower()
        if _truthy(os.environ.get("COMPACT_PRODUCTION_RELEASE")) and raw_mode not in ("off", "sample", "live"):
            errors.append(f"unapproved jobs mode for production release: {mode_env!r}")
        else:
            errors.extend(check_release_mode(dist, raw_mode, os.environ))
    if errors:
        print("RELEASE COMMERCE/MODE DIST GATE FAILED:")
        for e in errors:
            print(" - " + e)
        return 1
    print(f"RELEASE COMMERCE DIST GATE PASS: {result['stats']}")
    if mode_env is not None and str(mode_env).strip() != "":
        print(f"RELEASE MODE DIST GATE PASS: jobs.mode={str(mode_env).strip().lower()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
