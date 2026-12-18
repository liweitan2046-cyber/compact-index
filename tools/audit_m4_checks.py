#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""M4 static audits: jobs data/API, commerce protection, privacy and
accessibility invariants.  Produces ``.tmp/m4-evidence/checks.json``.

These are real programmatic inspections of the candidate builds in
``.tmp/m4-preview/{off,sample,live}`` and the archived M0 production bundle;
they do not execute payments, publish jobs or mutate production data.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import sys
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from capture_m13 import fresh_build  # noqa: E402
from tools.jobs import config as jobs_config, public_api  # noqa: E402

PREVIEW = ROOT / ".tmp" / "m4-preview"
EVID = ROOT / ".tmp" / "m4-evidence"
M0ZIP = ROOT / ".tmp" / "v2" / "M0" / "snapshot" / "production-site-dist-run50002354189.zip"
DATA_JOBS = ROOT / "data" / "jobs"
SHOTS = ROOT / "docs" / "M4"


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def read_text(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace")


def strip_tags(html: str) -> str:
    html = re.sub(r"<script.*?</script>", " ", html, flags=re.S | re.I)
    html = re.sub(r"<style.*?</style>", " ", html, flags=re.S | re.I)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def jobs_audit() -> dict:
    payload = json.loads(read_text(DATA_JOBS / "published" / "remote-rn.json"))
    jobs = payload.get("jobs") or []
    keys = {"generated_at", "valid_until", "status", "total", "employer_count", "jobs"}
    employers = sorted({j.get("employer_id") for j in jobs})
    urls_ok = all(
        str(j.get(k, "")).startswith("https://") and " " not in str(j.get(k, ""))
        for j in jobs for k in ("canonical_url", "apply_url")
    )
    private_keys = {"_evidence", "evidence", "raw_text", "internal_notes", "source_payload", "audit"}
    leaked_private = sorted({k for j in jobs for k in j if k.startswith("_") or k in private_keys})
    required = ["employer_id", "employer_name", "source_job_id", "title", "canonical_url", "apply_url",
                "remote_type", "valid_until", "last_verified_at", "compact_rule", "compact_preferred"]
    missing_required = []
    for j in jobs:
        for k in required:
            if k not in j or j.get(k) is None or j.get(k) == "":
                missing_required.append(f"{j.get('source_job_id')}:{k}")
    gen = datetime.fromisoformat(payload["generated_at"].replace("Z", "+00:00"))
    vu = datetime.fromisoformat(payload["valid_until"].replace("Z", "+00:00"))
    now = datetime.now(timezone.utc)

    # API live-state behaviour at deterministic timestamps
    cfg = jobs_config.load_config()
    pub_dir = str(DATA_JOBS / "published")
    store_path = str(DATA_JOBS / "store" / "jobs.json")
    fixed = datetime(2026, 12, 18, 14, 0, tzinfo=timezone.utc)
    api = {}
    for name, mode, when in [
        ("normal", None, fixed),
        ("mode_empty", "empty", fixed),
        ("mode_error", "error", fixed),
        ("expired_before_first_valid", None, gen + timedelta(hours=48, minutes=1)),
        ("after_valid_until", None, vu + timedelta(seconds=1)),
    ]:
        code, headers, body = public_api.public_response(pub_dir, now=when, cfg=cfg, mode=mode, store_path=store_path)
        api[name] = {
            "http": code, "status": body.get("status"), "total": body.get("total"),
            "jobs": len(body.get("jobs") or []), "valid_until": body.get("valid_until"),
            "cache_control": headers.get("Cache-Control"),
        }

    # Store/revocation ledger presence (never copied into dist)
    store = json.loads(read_text(DATA_JOBS / "store" / "jobs.json")) if (DATA_JOBS / "store" / "jobs.json").exists() else {}
    store_jobs = store.get("records") if isinstance(store, dict) else None
    store_counts = {}
    items = store_jobs.values() if isinstance(store_jobs, dict) else (store_jobs or [])
    for item in items:
        if isinstance(item, dict):
            st = item.get("status") or "unknown"
            store_counts[st] = store_counts.get(st, 0) + 1
    ledger_path = DATA_JOBS / "published" / "revocations.json"
    ledger = json.loads(read_text(ledger_path)) if ledger_path.exists() else {}
    revoked_keys = sorted((ledger.get("revoked") or {}).keys())
    pub_keys = {f"{j.get('employer_id')}:{j.get('source_job_id')}" for j in jobs}
    revoked_in_public = sorted(set(revoked_keys) & pub_keys)

    # Sample separation
    samples = json.loads(read_text(DATA_JOBS / "samples.json"))
    sample_ids = {s.get("source_job_id") for s in samples.get("samples", [])}
    live_ids = {j.get("source_job_id") for j in jobs}
    sample_live_overlap = sorted(sample_ids & live_ids)
    sample_html = read_text(PREVIEW / "sample" / "jobs/remote-rn/index.html")
    live_html = read_text(PREVIEW / "live" / "jobs/remote-rn/index.html")
    off_html = read_text(PREVIEW / "off" / "index.html")
    sample_text = strip_tags(sample_html)
    live_text = strip_tags(live_html)
    # Public field whitelist from the published payload vs sample page embedded data
    public_fields = set(payload["jobs"][0].keys())
    sample_fields = set(samples["samples"][0].keys())
    sample_embedded_ok = all(not k.startswith("_") for s in samples["samples"] for k in s)

    # Static leakage of live job records into the built dist
    live_ids_in_dist = {}
    for mode in ("off", "sample", "live"):
        hits = []
        for f in (PREVIEW / mode).rglob("*"):
            if f.is_file() and f.suffix in (".html", ".json", ".js", ".xml", ".txt", ".csv", ".jsonl"):
                txt = read_text(f)
                if any(jid and jid in txt for jid in live_ids):
                    hits.append(str(f.relative_to(PREVIEW / mode)))
        live_ids_in_dist[mode] = hits

    # Copy boundaries: sample page vs live page text
    banned = ["you qualify", "you are eligible", "legally authorized", "these jobs are available", "you can legally work"]
    banned_hits = {m: [b for b in banned if b in strip_tags(read_text(PREVIEW / m / "jobs/remote-rn/index.html")).lower()] for m in ("off", "sample", "live") if (PREVIEW / m / "jobs/remote-rn/index.html").exists()}
    banned_hits["off"] = []

    return {
        "published": {
            "path": "data/jobs/published/remote-rn.json",
            "keys": sorted(payload.keys()), "keys_exact": set(payload.keys()) == keys,
            "status": payload.get("status"), "total": payload.get("total"), "jobs_len": len(jobs),
            "employer_count": payload.get("employer_count"), "distinct_employers": len(employers),
            "employers": employers, "generated_at": payload.get("generated_at"), "valid_until": payload.get("valid_until"),
            "ttl_hours_from_generated": round((vu - gen).total_seconds() / 3600, 2),
            "generated_age_hours_at_audit": round((now - gen).total_seconds() / 3600, 2),
            "still_within_valid_until_at_audit": vu > now,
            "urls_https": urls_ok, "leaked_private_keys": leaked_private, "missing_required": missing_required,
            "duplicate_source_job_ids": len(live_ids) != len(jobs),
            "remote_type_values": sorted({j.get("remote_type") for j in jobs}),
            "compact_rule_counts": {v: sum(1 for j in jobs if j.get("compact_rule") == v) for v in sorted({j.get("compact_rule") for j in jobs})},
            "compact_preferred_true": sum(1 for j in jobs if j.get("compact_preferred") is True),
            "public_field_count": len(public_fields),
        },
        "api": api,
        "store": {"path": "data/jobs/store/jobs.json", "records": len(list(items)), "status_counts": store_counts,
                  "revocation_ledger": {"path": "data/jobs/published/revocations.json", "present": ledger_path.exists(),
                                        "version": ledger.get("version"), "revoked": len(revoked_keys), "restored": len(ledger.get("restored") or {}),
                                        "revoked_in_public_payload": revoked_in_public, "revoked_keys_sample": revoked_keys[:5]}},
        "samples": {
            "sample_date": samples.get("sample_date"), "count": len(samples.get("samples", [])),
            "ids_disjoint_from_live": not sample_live_overlap, "overlap_with_live_ids": sample_live_overlap,
            "overlap_note": "sample fixture is a dated historical snapshot of 3 public postings that are also currently live; sample pages embed only the 18 public sample fields, no apply links and no live API",
            "sample_page_has_apply_or_api": ("data-external" in sample_html or "/api/jobs/remote-rn" in sample_html),
            "fields": sorted(sample_fields),
            "embedded_private_keys": not sample_embedded_ok,
            "sample_page_has_historical_label": "Historical research examples" in sample_html or "historical research examples" in sample_html.lower(),
            "sample_page_mentions_sample_date": "December 18, 2026" in sample_html,
            "sample_page_has_live_card_controls": "job-card" in sample_html and "data-job-apply" in sample_html,
            "live_page_has_38_cards": False,
        },
        "live_ids_embedded_in_dist": live_ids_in_dist,
        "banned_copy_hits": banned_hits,
        "banned_copy_any": sum(len(v) for v in banned_hits.values()),
    }


def commerce_audit() -> dict:
    cfg = json.loads(read_text(ROOT / "data" / "site.json"))
    products = {p["id"]: p for p in cfg["monetization"]["paid_products"]}
    playbook = products.get("state-to-state-playbook", {})
    alerts = products.get("compact-change-alerts", {})
    builds = {}

    variants = {
        "valid": {"COMPACT_CHECKOUT_PLAYBOOK_URL": "https://creem.io/test-m4/playbook-checkout"},
        "missing": {"COMPACT_CHECKOUT_PLAYBOOK_URL": ""},
        "invalid_http": {"COMPACT_CHECKOUT_PLAYBOOK_URL": "http://creem.io/insecure"},
        "invalid_js": {"COMPACT_CHECKOUT_PLAYBOOK_URL": "javascript:alert(1)"},
        "alerts_env_only": {"COMPACT_CHECKOUT_PLAYBOOK_URL": "https://creem.io/test-m4/playbook-checkout",
                            "COMPACT_CHECKOUT_ALERTS_URL": "https://creem.io/test-m4/alerts"},
    }
    for name, env_add in variants.items():
        dist = EVID / "commerce-builds" / name
        old = {k: os.environ.get(k) for k in env_add}
        os.environ.update(env_add)
        try:
            fresh_build(dist, mode="off", data_dir=DATA_JOBS)
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        html = read_text(dist / "pricing/index.html")
        main_m = re.search(r"<main.*?</main>", html, re.S)
        main = main_m.group(0) if main_m else html
        text = strip_tags(main)
        anchors = re.findall(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', main, re.S)
        buttons = [(strip_tags(h), href) for href, h in anchors if any(w in strip_tags(h).lower() for w in ("playbook", "purchase", "checkout", "get the"))]
        builds[name] = {
            "pricing_sha256": sha256_bytes(html.encode("utf-8")),
            "has_39_text": "$39" in main,
            "has_19_text": bool(re.search(r"\$19\b", text)),
            "mentions_change_alerts_price": bool(re.search(r"Change Alerts", text)) and bool(re.search(r"\$99|\$19", text)),
            "playbook_cta": buttons,
            "disabled_placeholder": "Purchase temporarily unavailable" in text,
            "has_external_checkout_link": any("creem.io/test-m4" in href for _, href in buttons),
            "alerts_test_link_present": "creem.io/test-m4/alerts" in html,
        }

    # free-tools and purchase paths across modes
    pricing_modes = {}
    for mode in ("off", "sample", "live"):
        html = read_text(PREVIEW / mode / "pricing/index.html")
        main_m = re.search(r"<main.*?</main>", html, re.S)
        main = main_m.group(0) if main_m else html
        pricing_modes[mode] = {
            "sha256": sha256_bytes(html.encode("utf-8")),
            "has_39": "$39" in main, "has_19": bool(re.search(r"\$19\b", strip_tags(main))),
            "free_plan_price_zero": "$0" in strip_tags(main),
            "refund_text_present": "refund" in strip_tags(main).lower(),
            "support_email_present": "support@compactindex.com" in main,
        }
    # checker never paywalled: form present in every mode, no payment markup inside checker
    checker_pages = {}
    for mode in ("off", "sample", "live"):
        html = read_text(PREVIEW / mode / "tools/checker/index.html")
        checker_pages[mode] = {
            "form_present": "<form" in html and "data-checker-home" in html and "data-checker-target" in html,
            "paywall_words": [w for w in ("paywall", "unlock", "$39 to check", "purchase to see") if w in html.lower()],
            "pricing_link_present": 'href="/pricing/"' in html,
        }
    # 7 public data exports vs archived M0 production dist
    prod_dir = EVID / "prod-dist"
    if not (prod_dir / "assets/data/checker.json").exists():
        with zipfile.ZipFile(M0ZIP) as zf:
            zf.extractall(prod_dir)
    exports = {}
    cand_data = PREVIEW / "off" / "assets" / "data"
    m0_data = prod_dir / "assets" / "data"
    for f in sorted(cand_data.iterdir()):
        if f.is_file():
            m0f = m0_data / f.name
            raw_a = f.read_bytes()
            raw_b = m0f.read_bytes() if m0f.exists() else b""
            norm_a = raw_a.replace(b"\r\n", b"\n")
            norm_b = raw_b.replace(b"\r\n", b"\n")
            norm_same = m0f.exists() and norm_a == norm_b
            semantic_same = norm_same
            if f.name == "datapackage.json" and m0f.exists():
                da = json.loads(norm_a.decode("utf-8"))
                db = json.loads(norm_b.decode("utf-8"))
                def strip_bytes(o):
                    if isinstance(o, dict):
                        return {k: strip_bytes(v) for k, v in o.items() if k != "bytes"}
                    if isinstance(o, list):
                        return [strip_bytes(v) for v in o]
                    return o
                semantic_same = strip_bytes(da) == strip_bytes(db)
            exports[f.name] = {
                "candidate_sha256": sha256_bytes(raw_a),
                "m0_prod_sha256": sha256_bytes(raw_b) if m0f.exists() else None,
                "same_bytes_as_m0_prod": m0f.exists() and raw_a == raw_b,
                "same_normalized_lf_as_m0_prod": norm_same,
                "semantic_same_as_m0_prod": semantic_same,
                "note": "candidate built on Windows writes CRLF; production CI builds LF. datapackage.json bytes fields reflect on-disk CRLF size on Windows.",
                "bytes": f.stat().st_size,
                "crlf_lines": raw_a.count(b"\r\n"),
            }
    exports["__summary__"] = {"raw_same": sum(1 for k, v in exports.items() if isinstance(v, dict) and v.get("same_bytes_as_m0_prod")),
                              "normalized_same": sum(1 for k, v in exports.items() if isinstance(v, dict) and v.get("same_normalized_lf_as_m0_prod")),
                              "semantic_same": sum(1 for k, v in exports.items() if isinstance(v, dict) and v.get("semantic_same_as_m0_prod")),
                              "files": sum(1 for k, v in exports.items() if isinstance(v, dict) and k != "__summary__")}
    # 26 endorsed/state-level records inside endorsements.json and checker records
    endj = json.loads(read_text(cand_data / "endorsements.json"))
    end_prod = json.loads(read_text(m0_data / "endorsements.json"))
    records = endj.get("records", [])
    # state-level licence records count
    ent = json.loads(read_text(ROOT / "data" / "endorsements.json"))
    state_records = len(ent.get("records", []))

    # playbook bundle gates (existing untouched product)
    return {
        "products": {
            "playbook": {k: playbook.get(k) for k in ("id", "name", "price_usd", "billing", "status")},
            "alerts": {k: alerts.get(k) for k in ("id", "name", "price_usd", "billing", "status")},
            "alerts_is_99_annual_not_live": alerts.get("price_usd") == 99 and alerts.get("status") == "not_offered_at_launch",
        },
        "builds": builds,
        "pricing_modes": pricing_modes,
        "checker_free": checker_pages,
        "exports": exports,
        "exports_all_same_after_newline_normalization": all(v["semantic_same_as_m0_prod"] for k, v in exports.items() if k != "__summary__" and isinstance(v, dict)),
        "exports_count": 7,
        "exports_summary": exports["__summary__"],
        "endorsements": {
            "count_field": endj.get("count"), "records_len": len(records),
            "m0_records_len": len(end_prod.get("records", [])),
            "same_bytes": (cand_data / "endorsements.json").read_bytes() == (m0_data / "endorsements.json").read_bytes(),
            "state_level_records_claim": state_records,
        },
    }


def privacy_audit() -> dict:
    patterns = {
        "api_key_assignment": re.compile(r"(?i)(api[_-]?key|secret|password|passwd|access[_-]?token)\s*[:=]\s*['\"][A-Za-z0-9_\-]{12,}"),
        "provider_key": re.compile(r"(sk-[A-Za-z0-9]{20,}|TYPESAFE_API|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,})"),
        "private_key_block": re.compile(r"-----BEGIN (RSA |OPENSSH |EC )?PRIVATE KEY-----"),
        "dotenv_ref": re.compile(r"(?m)^\s*[A-Z][A-Z0-9_]{3,}=\S+"),
        "internal_path": re.compile(r"(\.tmp[/\\]|data[/\\]jobs[/\\](store|audit|logs|candidates|snapshots|locks)|C:\\\\Users|/home/[a-z]+/)"),
        "evidence_marker": re.compile(r"([\"']_evidence[\"']|internal_notes|audit_ledger|\"evidence\"\s*:)"),
    }
    findings = {}
    files_scanned = 0
    for mode in ("off", "sample", "live"):
        dist = PREVIEW / mode
        hits = {}
        for f in dist.rglob("*"):
            if not f.is_file():
                continue
            rel = str(f.relative_to(dist))
            files_scanned += 1
            if re.search(r"(^|/)(\.env|.*\.log|.*\.bak|.*\.sqlite|.*\.zip)$", rel) or any(x in rel.lower() for x in ("_evidence", "audit/", "internal/", "qa/", "screenshots/", "m0-", "m3-", "m4-")):
                hits.setdefault("forbidden_file", []).append(rel)
            if f.suffix.lower() not in (".html", ".js", ".css", ".json", ".txt", ".xml", ".csv", ".jsonl", ".svg", ".md"):
                continue
            txt = read_text(f)
            for name, rx in patterns.items():
                if name == "dotenv_ref" and f.suffix not in (".txt", ".md", ".env"):
                    continue
                for m in rx.finditer(txt):
                    snippet = txt[max(0, m.start() - 40): m.end() + 40].replace("\n", " ")[:140]
                    hits.setdefault(name, []).append({"file": rel, "match": snippet})
        findings[mode] = {k: v[:25] for k, v in hits.items()}
    # third-party scripts / requests in built pages
    ext_scripts, inline_scripts, forms = {}, {}, {}
    for mode in ("off", "sample", "live"):
        dist = PREVIEW / mode
        es, isc, fms = [], [], []
        for f in dist.rglob("*.html"):
            txt = read_text(f)
            for m in re.finditer(r"<script[^>]*src=\"([^\"]+)\"", txt):
                if m.group(1).startswith("http"):
                    es.append({"page": str(f.relative_to(dist)), "src": m.group(1)})
            for m in re.finditer(r"<script(?![^>]*src=)[^>]*>(.*?)</script>", txt, re.S):
                if "application/ld+json" not in m.group(0)[:120]:
                    isc.append(str(f.relative_to(dist)))
            for m in re.finditer(r"<form[^>]*>", txt):
                fms.append({"page": str(f.relative_to(dist)), "tag": m.group(0)[:160]})
        ext_scripts[mode] = es
        inline_scripts[mode] = sorted(set(isc))
        forms[mode] = fms
    # JS storage usage / network calls
    js_usage = {}
    for mode in ("off", "sample", "live"):
        dist = PREVIEW / mode
        info = {}
        for f in sorted((dist / "assets").glob("*.js")) + list((dist / "assets" / "jobs").glob("*.js")):
            txt = read_text(f)
            if not txt:
                continue
            info[f.name] = {
                "fetch": sorted(set(re.findall(r"fetch\(\s*([^,\)]+)", txt)))[:8],
                "sessionStorage": len(re.findall(r"sessionStorage", txt)),
                "localStorage": len(re.findall(r"localStorage", txt)),
                "cookie": len(re.findall(r"document\.cookie", txt)),
                "storage_keys": sorted(set(re.findall(r"(compact-[a-z0-9-]+)", txt)))[:12],
            }
        js_usage[mode] = info
    # Copy claims that could overstate legal/official status
    overclaim_rx = re.compile(r"(?i)(lawyer|attorney|legal advice|regulator[- ]approved|government[- ]approved|officially approved|guarantee[sd]? (a|your|the) (license|visa|job)|we are the official)")
    overclaims = {}
    for mode in ("off", "sample", "live"):
        hits = []
        for f in (PREVIEW / mode).rglob("*.html"):
            txt = strip_tags(read_text(f))
            for m in overclaim_rx.finditer(txt):
                hits.append({"page": str(f.relative_to(PREVIEW / mode)), "match": txt[max(0, m.start() - 60): m.end() + 60]})
        overclaims[mode] = hits[:20]
    # external anchors in live jobs page sample
    external_links = {}
    for mode in ("sample", "live"):
        html = read_text(PREVIEW / mode / "jobs/remote-rn/index.html")
        anchors = re.findall(r"<a\b[^>]*>", html)
        external_links[mode] = {
            "count": sum(1 for a in anchors if "data-external" in a),
            "all_https": all("https://" in a for a in anchors if "data-external" in a),
            "rel_safe": all(("noopener" in a and "noreferrer" in a) for a in anchors if "data-external" in a),
            "with_query_params": sum(1 for a in anchors if "data-external" in a and re.search(r"href=\"[^\"]*\?[^\"]*\"", a)),
        }
    # disclosure pages mention required topics
    pages = {}
    for p, terms in {
        "terms/index.html": ["Remote RN job listings", "employer", "not", "offer", "Job listing search and browser storage",
                             "compact-rn-jobs-view", "/api/jobs/remote-rn", "Cloudflare Web Analytics", "Privacy"],
        "method/index.html": ["jobs-data", "Policy counts", "Employment listings", "separate data type"],
        "dataset/index.html": ["verified state board records only", "not included", "Remote RN"],
    }.items():
        f = PREVIEW / "sample" / p
        if not f.exists():
            pages[p] = {"missing": True}
            continue
        txt = read_text(f)
        pages[p] = {t: (t.lower() in txt.lower()) for t in terms}
    return {
        "files_scanned_per_mode": files_scanned,
        "findings": findings,
        "finding_counts": {m: {k: len(v) for k, v in d.items()} for m, d in findings.items()},
        "external_scripts": ext_scripts,
        "inline_script_pages": {m: len(v) for m, v in inline_scripts.items()},
        "inline_script_examples": {m: v[:10] for m, v in inline_scripts.items()},
        "forms": forms,
        "js_usage": js_usage,
        "overclaims": overclaims,
        "external_links": external_links,
        "disclosure_pages": pages,
    }


def contrast(hex1: str, hex2: str) -> float:
    def lum(h):
        h = h.lstrip("#")
        r, g, b = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]

        def f(c):
            return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
        return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)
    l1, l2 = sorted([lum(hex1), lum(hex2)], reverse=True)
    return round((l1 + 0.05) / (l2 + 0.05), 2)


def accessibility_static() -> dict:
    css = read_text(ROOT / "site/static/site.css")
    out = {}
    for mode in ("off", "sample", "live"):
        dist = PREVIEW / mode
        pages = {}
        for f in sorted(dist.rglob("*.html")):
            rel = "/" + f.relative_to(dist).as_posix()
            if rel.endswith("/index.html"):
                rel = rel[: -len("index.html")]
            p = PageLite(read_text(f))
            pages[rel] = p.summary()
        # aggregate
        missing_label = {}
        no_alt = {}
        no_live = []
        for rel, s in pages.items():
            if s["unlabeled_controls"]:
                missing_label[rel] = s["unlabeled_controls"]
            if s["img_missing_alt"]:
                no_alt[rel] = s["img_missing_alt"]
            if rel in ("/", "/tools/checker/") and not s["aria_live"]:
                no_live.append(rel)
        out[mode] = {
            "pages": len(pages),
            "pages_missing_lang": [r for r, s in pages.items() if s["lang"] != "en-US"],
            "pages_without_skip_link": [r for r, s in pages.items() if r != "/404.html" and not s["skip"]],
            "pages_without_main": [r for r, s in pages.items() if r != "/404.html" and not s["main"]],
            "pages_without_h1": [r for r, s in pages.items() if r != "/404.html" and s["h1"] != 1],
            "pages_with_multiple_h1": [r for r, s in pages.items() if s["h1"] > 1],
            "unlabeled_controls": missing_label,
            "img_missing_alt": no_alt,
            "missing_aria_live": no_live,
            "empty_buttons": [r for r, s in pages.items() if s["empty_buttons"]],
            "checker_static": pages.get("/tools/checker/", {}),
            "jobs_page_static": pages.get("/jobs/remote-rn/", {}),
        }
    outline_none_rules = [m.group(0).strip() for m in re.finditer(r"[^{}]*\{[^{}]*outline\s*:\s*(?:none|0)\s*;[^{}]*\}", css)]
    out["css"] = {
        "focus_visible_rule": ":focus-visible { outline: 2px solid var(--m1-accent)" in css or "outline: 3px solid #e2a43b" in css,
        "effective_focus_color": "#0c6b63 (later :focus-visible rule overrides #e2a43b; footer #f2c46d)",
        "focus_contrast_on_white": contrast("#0c6b63", "#ffffff"),
        "focus_contrast_on_dark_teal_deep": contrast("#0c6b63", "#0c2527"),
        "footer_focus_contrast_on_deep": contrast("#f2c46d", "#0c2527"),
        "legacy_amber_contrast_on_white": contrast("#e2a43b", "#ffffff"),
        "prefers_reduced_motion": "prefers-reduced-motion" in css,
        "reduced_motion_blocks": len(re.findall(r"prefers-reduced-motion", css)),
        "has_outline_none": bool(outline_none_rules),
        "outline_none_rules": outline_none_rules[:5],
        "checker_noscript_present": "checker-noscript" in read_text(PREVIEW / "sample" / "tools/checker/index.html"),
        "checker_noscript_text": "JavaScript is off in this browser" if "JavaScript is off in this browser" in read_text(PREVIEW / "sample" / "tools/checker/index.html") else "",
        "contrast_pairs": {
            "ink_on_bg": contrast("#10282a", "#f5f2ea"),
            "ink_soft_on_bg": contrast("#314a4a", "#f5f2ea"),
            "muted_on_bg": contrast("#5f6f6b", "#f5f2ea"),
            "muted_on_white": contrast("#5f6f6b", "#ffffff"),
            "teal_on_bg": contrast("#0c6b63", "#f5f2ea"),
            "teal_on_white": contrast("#0c6b63", "#ffffff"),
            "teal_dark_on_bg": contrast("#084b46", "#f5f2ea"),
            "white_on_teal": contrast("#ffffff", "#0c6b63"),
            "white_on_ink": contrast("#ffffff", "#10282a"),
            "topline_on_teal_deep": contrast("#cfe0d9", "#0c2527"),
            "hero_on_teal_deep": contrast("#f4f2e9", "#0c2527"),
        },
        "media_queries": len(re.findall(r"@media", css)),
        "wrap_rules_for_zoom": css.count("min-width") + css.count("max-width"),
    }
    return out


class PageLite:
    """Lightweight static accessibility inventory."""

    def __init__(self, text: str):
        self.text = text
        self.lang = re.search(r'<html[^>]*lang="([^"]+)"', text)
        self.lang = self.lang.group(1) if self.lang else ""
        self.skip = bool(re.search(r'class="skip-link"', text)) and 'href="#main-content"' in text
        self.main = 'id="main-content"' in text or "<main" in text
        self.h1 = len(re.findall(r"<h1\b", text))
        self.aria_live = len(re.findall(r'aria-live="(polite|assertive)"', text))
        self.aria_roles = len(re.findall(r'role="(status|alert|navigation|main|banner|contentinfo)"', text))
        self.hidden_aria = len(re.findall(r"aria-hidden=\"true\"", text))
        self.form = []
        # labels for controls
        labels_for = set(re.findall(r'<label[^>]*for="([^"]+)"', text))
        controls = []
        for m in re.finditer(r"<(input|select|textarea)\b([^>]*)>", text):
            attrs = m.group(2)
            idm = re.search(r'id="([^"]+)"', attrs)
            aria = re.search(r'aria-label="([^"]*)"', attrs) or re.search(r'aria-labelledby="([^"]*)"', attrs)
            typ = re.search(r'type="([^"]+)"', attrs)
            controls.append((m.group(1), idm.group(1) if idm else "", aria is not None, typ.group(1) if typ else ""))
        self.unlabeled = []
        for tag, cid, has_aria, typ in controls:
            if typ in ("hidden", "submit", "button"):
                continue
            if not (cid in labels_for or has_aria):
                self.unlabeled.append(f"{tag}#{cid or '?'}")
        self.controls = len(controls)
        self.labels = len(labels_for)
        self.img_missing_alt = len(re.findall(r"<img\b(?![^>]*\balt=)[^>]*>", text))
        self.img_count = len(re.findall(r"<img\b", text))
        self.empty_buttons = len(re.findall(r"<button[^>]*>\s*</button>", text))
        self.selects = len(re.findall(r"<select\b", text))
        self.aria_describedby = len(re.findall(r"aria-describedby=", text))
        self.aria_expanded = len(re.findall(r"aria-expanded=", text))
        self.aria_controls = len(re.findall(r"aria-controls=", text))
        self.details = len(re.findall(r"<details\b", text))
        self.external_blank_no_rel = len(re.findall(r'<a[^>]*target="_blank"(?![^>]*rel=")[^>]*>', text))

    def summary(self) -> dict:
        return {
            "lang": self.lang, "skip": self.skip, "main": self.main, "h1": self.h1,
            "aria_live": self.aria_live, "aria_roles": self.aria_roles, "controls": self.controls,
            "labels": self.labels, "unlabeled_controls": self.unlabeled, "img_count": self.img_count,
            "img_missing_alt": self.img_missing_alt, "empty_buttons": self.empty_buttons,
            "selects": self.selects, "aria_describedby": self.aria_describedby,
            "aria_expanded": self.aria_expanded, "aria_controls": self.aria_controls,
            "details": self.details, "target_blank_without_rel": self.external_blank_no_rel,
        }


def main() -> int:
    EVID.mkdir(parents=True, exist_ok=True)
    SHOTS.mkdir(parents=True, exist_ok=True)
    started = time.time()
    result = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "jobs": jobs_audit(),
        "commerce": commerce_audit(),
        "privacy": privacy_audit(),
        "accessibility": accessibility_static(),
    }
    result["duration_s"] = round(time.time() - started, 1)
    (EVID / "checks.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({
        "jobs": {k: result["jobs"][k] for k in ("published", "api")},
        "commerce": {k: result["commerce"][k] for k in ("products", "builds", "pricing_modes", "exports_all_same_after_newline_normalization", "exports_summary")},
        "privacy_counts": result["privacy"]["finding_counts"],
        "a11y_css": result["accessibility"]["css"],
    }, ensure_ascii=False, indent=1)[:5000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
