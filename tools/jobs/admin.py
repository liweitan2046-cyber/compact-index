# -*- coding: utf-8 -*-
"""Local single-operator review console for CompactIndex jobs (M5.1).

Runs only on 127.0.0.1. No authentication is needed because it refuses any
non-loopback binding and validates the Host header; it must never be exposed
as a public page or deployed to the public site.

Usage:
    python -m tools.jobs.admin [--port 8787] [--no-browser]

Features (15):
 1 effective verified jobs list
 2 pending jobs list
 3 raw evidence viewer
 4 specific pending reasons
 5 field changes before/after (change_history + field_change entries)
 6 re-verify a single job (live fetch + rules)
 7 manual confirm / reject
 8 manual close / archive
 9 today's new records (UTC)
10 today's expired / invalidated records (UTC)
11 reopen to pending
12 per-source run status
13 export CSV / JSON
14 all anomaly records (reviews log + pending/closed/expired/change events)
15 latest collection & verification times
"""
import argparse
import csv
import html
import io
import json
import os
import sys
import threading
import time
import urllib.parse
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import build_public as build_public_mod
from . import collect as collect_mod
from . import config, http_client, models, publish, store as store_mod

HOST = "127.0.0.1"
EVIDENCE_PREFIXES = (
    "research/rn-supply/evidence/",
    "data/jobs/snapshots/",
    "data/jobs/logs/",
)


def _esc(v):
    return html.escape("" if v is None else str(v), quote=True)


def _today_utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _load():
    cfg = config.load_config()
    store = store_mod.load_store()
    sources_map, _ = config.load_sources()
    return cfg, store, sources_map


def _summary(store, now):
    counts = {}
    eff_counts = {}
    for rec in store["records"].values():
        st = rec.get("status") or "unknown"
        counts[st] = counts.get(st, 0) + 1
        eff = models.effective_status(rec, now)
        eff_counts[eff] = eff_counts.get(eff, 0) + 1
    return counts, eff_counts


def _latest_logs(limit=5):
    logs = []
    logs_dir = config.LOGS_DIR
    if os.path.isdir(logs_dir):
        files = sorted((f for f in os.listdir(logs_dir) if f.startswith("collect-") and f.endswith(".json")),
                       reverse=True)
        for name in files[:limit]:
            try:
                data = json.load(open(os.path.join(logs_dir, name), encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            logs.append({
                "file": name, "run_id": data.get("run_id"), "mode": data.get("mode"),
                "started": data.get("started_at"), "finished": data.get("finished_at"),
                "elapsed": data.get("elapsed_seconds"), "now": data.get("now_utc"),
                "verification_counts": data.get("verification_counts"),
                "discovery": data.get("discovery"),
            })
    return logs


def _audit_entries(store, limit=300):
    entries = []
    rp = config.REVIEWS_PATH
    if os.path.exists(rp):
        for line in open(rp, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                entries.append({"kind": "review", **json.loads(line)})
            except Exception:  # noqa: BLE001
                continue
    for key, rec in store["records"].items():
        for ch in rec.get("change_history") or []:
            entries.append({"kind": "change", "job_key": key, **ch})
    entries.sort(key=lambda e: e.get("at") or "", reverse=True)
    return entries[:limit]


def _all_anomalies(store, now):
    rows = []
    for key, rec in sorted(store["records"].items()):
        eff = models.effective_status(rec, now)
        reasons = rec.get("pending_reason_codes") or rec.get("verification_errors") or []
        if eff in ("pending", "expired", "closed", "rejected") or reasons or rec.get("change_history"):
            rows.append({"key": key, "status": rec.get("status"), "effective": eff,
                         "reasons": reasons, "review_reason": rec.get("review_reason"),
                         "last_verified_at": rec.get("last_verified_at"),
                         "valid_until": rec.get("valid_until"),
                         "changes": len(rec.get("change_history") or [])})
    return rows


def _safe_evidence_path(rel):
    if not rel:
        return None
    rel_norm = rel.replace("\\", "/")
    if not any(rel_norm.startswith(p) for p in EVIDENCE_PREFIXES):
        return None
    root = os.path.normpath(config.ROOT)
    full = os.path.normpath(os.path.join(root, rel_norm))
    try:
        inside = os.path.relpath(full, root).replace("\\", "/")
    except ValueError:
        return None
    if inside.startswith("..") or not any(inside.startswith(p) for p in EVIDENCE_PREFIXES):
        return None
    return full


PAGE_HEAD = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>CompactIndex Jobs Review Console (local)</title>
<style>
body{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;margin:0;background:#f5f7fa;color:#17212b}
header{background:#0f2a43;color:#fff;padding:12px 20px}
header a{color:#dbeafe;margin-right:14px;text-decoration:none}
main{padding:18px 22px;max-width:1400px}
h1{font-size:20px;margin:0 0 12px}h2{font-size:16px;margin:22px 0 8px}
table{border-collapse:collapse;width:100%;background:#fff;font-size:13px}
th,td{border:1px solid #d7dee6;padding:6px 8px;text-align:left;vertical-align:top}
th{background:#eef2f7}
.badge{display:inline-block;padding:1px 7px;border-radius:10px;font-size:11px;font-weight:600}
.s-verified,.s-ok{background:#dcfce7;color:#166534}.s-pending{background:#fef9c3;color:#854d0e}
.s-expired{background:#e5e7eb;color:#374151}.s-closed,.s-rejected,.s-archived{background:#fee2e2;color:#991b1b}
.btn{display:inline-block;padding:4px 10px;background:#1d4ed8;color:#fff;border:0;border-radius:4px;cursor:pointer;text-decoration:none;font-size:12px;margin:2px}
.btn.warn{background:#b45309}.btn.danger{background:#b91c1c}.btn.gray{background:#4b5563}
form.inline{display:inline}
input[type=text],select,textarea{padding:4px 6px;border:1px solid #cbd5e1;border-radius:4px;font-size:12px}
.card{background:#fff;border:1px solid #d7dee6;border-radius:6px;padding:12px 14px;margin-bottom:12px}
.kv td:first-child{width:220px;color:#475569}
pre{white-space:pre-wrap;word-break:break-word;background:#fff;border:1px solid #d7dee6;padding:10px;font-size:12px;max-height:480px;overflow:auto}
.muted{color:#64748b;font-size:12px}
.flash{background:#ecfdf5;border:1px solid #86efac;padding:8px 12px;border-radius:4px;margin-bottom:10px}
.err{background:#fef2f2;border:1px solid #fca5a5;padding:8px 12px;border-radius:4px;margin-bottom:10px}
</style></head><body>
<header><strong>CompactIndex Jobs Review Console</strong> &nbsp;
<a href="/">Dashboard</a><a href="/jobs?view=verified">Verified</a><a href="/jobs?view=pending">Pending</a>
<a href="/jobs?view=all">All jobs</a><a href="/sources">Sources</a><a href="/audit">Anomalies</a>
<a href="/export?format=csv">CSV</a><a href="/export?format=json">JSON</a></header><main>
"""

PAGE_FOOT = "</main></body></html>"


def _badge(status):
    return f'<span class="badge s-{_esc(status)}">{_esc(status)}</span>'


def _render_dashboard(store, now, cfg, flash="", error=""):
    counts, eff_counts = _summary(store, now)
    today = now.strftime("%Y-%m-%d")
    new_today = [(k, r) for k, r in sorted(store["records"].items())
                 if (r.get("first_seen_at") or "")[:10] == today]
    expired_today = []
    for k, r in sorted(store["records"].items()):
        if r.get("status") == "verified" and models.effective_status(r, now) == "expired":
            expired_today.append((k, r))
        elif (r.get("last_verified_at") or "")[:10] == today and r.get("status") in ("closed", "rejected"):
            expired_today.append((k, r))
    logs = _latest_logs()
    last_verified = sorted([r.get("last_verified_at") for r in store["records"].values() if r.get("last_verified_at")], reverse=True)
    body = [PAGE_HEAD]
    if flash:
        body.append(f'<div class="flash">{_esc(flash)}</div>')
    if error:
        body.append(f'<div class="err">{_esc(error)}</div>')
    body.append(f"<h1>Dashboard</h1><p class='muted'>Local time basis (UTC): {_esc(models.iso(now))} &middot; store updated_at: {_esc(store.get('updated_at'))}</p>")
    body.append("<div class='card'><table class='kv'>")
    body.append(f"<tr><td>Stored records</td><td>{len(store['records'])}</td></tr>")
    body.append("<tr><td>Stored status counts</td><td>" + " ".join(f"{_badge(k)} {v}" for k, v in sorted(counts.items())) + "</td></tr>")
    body.append("<tr><td>Effective status (now)</td><td>" + " ".join(f"{_badge(k)} {v}" for k, v in sorted(eff_counts.items())) + "</td></tr>")
    body.append(f"<tr><td>New today (UTC)</td><td>{len(new_today)}</td></tr>")
    body.append(f"<tr><td>Expired / invalidated today (UTC)</td><td>{len(expired_today)}</td></tr>")
    body.append(f"<tr><td>Latest verification</td><td>{_esc(last_verified[0] if last_verified else 'never')}</td></tr>")
    body.append(f"<tr><td>Latest collection run</td><td>{_esc((logs[0]['file'] + ' @ ' + str(logs[0]['finished'])) if logs else 'none')}</td></tr>")
    body.append("</table></div>")
    body.append("<h2>Recent collection runs</h2><table><tr><th>Run</th><th>Mode</th><th>Started</th><th>Finished</th><th>Elapsed s</th><th>Counts</th></tr>")
    for lg in logs:
        body.append(f"<tr><td>{_esc(lg['file'])}</td><td>{_esc(lg['mode'])}</td><td>{_esc(lg['started'])}</td>"
                    f"<td>{_esc(lg['finished'])}</td><td>{_esc(lg['elapsed'])}</td>"
                    f"<td>{_esc(json.dumps(lg['verification_counts'] or {}, ensure_ascii=False))}</td></tr>")
    body.append("</table>")
    body.append("<h2>Today's new records (UTC)</h2>")
    if new_today:
        body.append("<table><tr><th>Key</th><th>Title</th><th>Status</th><th>First seen</th></tr>")
        for k, r in new_today[:50]:
            body.append(f"<tr><td><a href='/job?key={urllib.parse.quote(k)}'>{_esc(k)}</a></td>"
                        f"<td>{_esc(r.get('title'))}</td><td>{_badge(models.effective_status(r, now))}</td><td>{_esc(r.get('first_seen_at'))}</td></tr>")
        body.append("</table>")
    else:
        body.append("<p class='muted'>No records first seen today.</p>")
    body.append("<h2>Today's expired / invalidated records (UTC)</h2>")
    if expired_today:
        body.append("<table><tr><th>Key</th><th>Stored</th><th>Effective</th><th>Last verified</th><th>Valid until</th></tr>")
        for k, r in expired_today[:50]:
            body.append(f"<tr><td><a href='/job?key={urllib.parse.quote(k)}'>{_esc(k)}</a></td>"
                        f"<td>{_badge(r.get('status'))}</td><td>{_badge(models.effective_status(r, now))}</td>"
                        f"<td>{_esc(r.get('last_verified_at'))}</td><td>{_esc(r.get('valid_until'))}</td></tr>")
        body.append("</table>")
    else:
        body.append("<p class='muted'>None.</p>")
    body.append(PAGE_FOOT)
    return "".join(body)


def _render_jobs(store, now, view, q=""):
    rows = []
    for key, rec in sorted(store["records"].items()):
        eff = models.effective_status(rec, now)
        if view == "verified" and eff != "verified":
            continue
        if view == "pending" and eff != "pending":
            continue
        if view not in ("all", "verified", "pending") and rec.get("status") != view:
            continue
        if q and q.lower() not in json.dumps(rec, ensure_ascii=False).lower():
            continue
        rows.append((key, rec, eff))
    body = [PAGE_HEAD, f"<h1>Jobs — {_esc(view)} ({len(rows)})</h1>",
            "<p><a class='btn gray' href='/'>Dashboard</a> "
            "<a class='btn gray' href='/jobs?view=verified'>Effective verified</a> "
            "<a class='btn gray' href='/jobs?view=pending'>Pending</a> "
            "<a class='btn gray' href='/jobs?view=all'>All</a></p>",
            "<table><tr><th>Key</th><th>Employer</th><th>Title</th><th>Stored</th><th>Effective</th>"
            "<th>Compact</th><th>Last verified</th><th>Valid until</th><th>Reasons</th></tr>"]
    for key, rec, eff in rows:
        reasons = rec.get("pending_reason_codes") or rec.get("verification_errors") or []
        body.append(
            f"<tr><td><a href='/job?key={urllib.parse.quote(key)}'>{_esc(key)}</a></td>"
            f"<td>{_esc(rec.get('employer_name'))}</td><td>{_esc(rec.get('title'))}</td>"
            f"<td>{_badge(rec.get('status'))}</td><td>{_badge(eff)}</td>"
            f"<td>{_esc(rec.get('compact_rule'))}{' (pref)' if rec.get('compact_preferred') else ''}</td>"
            f"<td>{_esc(rec.get('last_verified_at'))}</td><td>{_esc(rec.get('valid_until'))}</td>"
            f"<td>{_esc(', '.join(reasons) if isinstance(reasons, list) else reasons)}</td></tr>")
    body.append("</table>" + PAGE_FOOT)
    return "".join(body)


def _render_job(store, now, key, flash="", error=""):
    rec = store["records"].get(key)
    if not rec:
        return PAGE_HEAD + f"<div class='err'>Record not found: {_esc(key)}</div>" + PAGE_FOOT
    eff = models.effective_status(rec, now)
    evd = rec.get("evaluation_details") or {}
    ann = rec.get("annotations") or {}
    body = [PAGE_HEAD]
    if flash:
        body.append(f"<div class='flash'>{_esc(flash)}</div>")
    if error:
        body.append(f"<div class='err'>{_esc(error)}</div>")
    body.append(f"<h1>{_esc(key)} — {_esc(rec.get('title'))}</h1>")
    body.append(f"<p>{_badge(rec.get('status'))} effective: {_badge(eff)} &nbsp; "
                f"<a class='btn gray' href='/jobs?view=all'>Back to list</a></p>")
    body.append("<div class='card'><h2>Pending / review reasons</h2>")
    reasons = rec.get("pending_reason_codes") or rec.get("verification_errors") or []
    checks = rec.get("checks") or {}
    body.append(f"<p><strong>Reasons:</strong> {_esc(', '.join(reasons) if isinstance(reasons, list) else reasons) or 'none'}</p>")
    body.append(f"<p><strong>Failed checks:</strong> {_esc(', '.join(k for k, v in checks.items() if not v)) or 'none'}</p>")
    body.append(f"<p><strong>Review reason text:</strong> {_esc(rec.get('review_reason'))}</p></div>")

    body.append("<div class='card'><h2>Manual actions</h2>")
    body.append("<p class='muted'>Every action requires a reason and is appended to data/jobs/audit/reviews.jsonl with time, type, before/after status and evidence. Confirm cannot bypass expired / closed / missing identity / unavailable application rules.</p>")
    for action, label, cls in (("confirm", "Confirm (publishable)", ""), ("reject", "Reject", "danger"),
                               ("close", "Close", "warn"), ("archive", "Archive", "gray"), ("reopen", "Reopen to pending", "gray")):
        body.append(f"<form class='inline' method='post' action='/action'><input type='hidden' name='key' value='{_esc(key)}'>"
                    f"<input type='hidden' name='action' value='{action}'>"
                    f"<input type='text' name='reason' placeholder='reason (required)' size='34'>"
                    f"<input type='text' name='evidence' placeholder='evidence note' size='24'>"
                    f"<button class='btn {cls}'>{label}</button></form> ")
    body.append("<hr><form method='post' action='/reverify'><input type='hidden' name='key' value='" + _esc(key) + "'>"
                "<button class='btn'>Re-verify now (live fetch)</button> <span class='muted'>Fetches official page and apply entry, re-runs semantic rules, updates evidence and timestamps.</span></form></div>")

    body.append("<div class='card'><h2>Fields</h2><table class='kv'>")
    skip = {"evaluation_details", "annotations", "change_history", "allowed_hosts"}
    for k in sorted(rec):
        if k in skip:
            continue
        v = rec[k]
        if isinstance(v, (dict, list)):
            v = json.dumps(v, ensure_ascii=False)
        body.append(f"<tr><td>{_esc(k)}</td><td>{_esc(v)}</td></tr>")
    body.append("</table></div>")

    body.append("<div class='card'><h2>Evidence quotes &amp; semantic derivation</h2><table class='kv'>")
    body.append(f"<tr><td>remote_quote</td><td>{_esc(ann.get('remote_quote'))}</td></tr>")
    body.append(f"<tr><td>license_quote</td><td>{_esc(ann.get('license_quote'))}</td></tr>")
    body.append(f"<tr><td>rn_quote</td><td>{_esc(ann.get('rn_quote'))}</td></tr>")
    body.append(f"<tr><td>compact_evidence_quote</td><td>{_esc(ann.get('compact_evidence_quote'))}</td></tr>")
    body.append(f"<tr><td>derived compact</td><td>{_esc(json.dumps(rec.get('derived_compact'), ensure_ascii=False))}</td></tr>")
    body.append(f"<tr><td>quotes check</td><td>{_esc(json.dumps(evd.get('quotes'), ensure_ascii=False))}</td></tr>")
    body.append(f"<tr><td>fields check</td><td>{_esc(json.dumps(evd.get('fields'), ensure_ascii=False))}</td></tr>")
    body.append(f"<tr><td>timing</td><td>{_esc(json.dumps(evd.get('timing'), ensure_ascii=False))}</td></tr>")
    body.append("</table></div>")

    body.append("<div class='card'><h2>Raw evidence files</h2>")
    paths = []
    for p in (rec.get("evidence_path"), rec.get("apply_evidence_path")):
        if p and p not in paths:
            paths.append(p)
    for p in (rec.get("live_evidence_paths") or []):
        if p and p not in paths:
            paths.append(p)
    if paths:
        body.append("<ul>")
        for p in paths:
            body.append(f"<li><a href='/evidence?path={urllib.parse.quote(p)}'>{_esc(p)}</a></li>")
        body.append("</ul>")
    else:
        body.append("<p class='muted'>No evidence files recorded yet.</p>")
    body.append("</div>")

    body.append("<div class='card'><h2>Change history (before / after)</h2>")
    hist = rec.get("change_history") or []
    if hist:
        body.append("<table><tr><th>At</th><th>Type</th><th>Field</th><th>Before</th><th>After</th><th>Reason</th></tr>")
        for ch in hist:
            if ch.get("type") == "field_change":
                body.append(f"<tr><td>{_esc(ch.get('at'))}</td><td>{_esc(ch.get('type'))}</td><td>{_esc(ch.get('field'))}</td>"
                            f"<td>{_esc(ch.get('old'))}</td><td>{_esc(ch.get('new'))}</td><td>{_esc(ch.get('reason'))}</td></tr>")
            else:
                body.append(f"<tr><td>{_esc(ch.get('at'))}</td><td>{_esc(ch.get('type'))}</td><td>-</td>"
                            f"<td>{_esc(ch.get('from') or ch.get('old_hash'))}</td><td>{_esc(ch.get('to') or ch.get('new_hash'))}</td>"
                            f"<td>{_esc(ch.get('reason'))}</td></tr>")
        body.append("</table>")
    else:
        body.append("<p class='muted'>No recorded changes.</p>")
    body.append("</div>" + PAGE_FOOT)
    return "".join(body)


def _render_sources(sources_map):
    body = [PAGE_HEAD, "<h1>Data sources</h1>",
            "<table><tr><th>Employer</th><th>ATS</th><th>Status</th><th>Automatable</th><th>Last success</th>"
            "<th>Last failure</th><th>Consecutive failures</th><th>Last error</th><th>Verified jobs</th><th>Official careers URL</th></tr>"]
    for eid, s in sorted(sources_map.items()):
        body.append(f"<tr><td>{_esc(s.get('employer_name'))} <span class='muted'>{_esc(eid)}</span></td>"
                    f"<td>{_esc(s.get('ats_platform'))}</td><td>{_badge(s.get('status'))}</td>"
                    f"<td>{_esc(s.get('automatable'))}</td><td>{_esc(s.get('last_success_at'))}</td>"
                    f"<td>{_esc(s.get('last_failure_at'))}</td><td>{_esc(s.get('consecutive_failures'))}</td>"
                    f"<td>{_esc(s.get('last_error'))}</td><td>{_esc(s.get('verified_jobs'))}</td>"
                    f"<td>{_esc(s.get('official_careers_url'))}</td></tr>")
    body.append("</table>" + PAGE_FOOT)
    return "".join(body)


def _render_audit(store, now):
    entries = _audit_entries(store)
    anomalies = _all_anomalies(store, now)
    body = [PAGE_HEAD, "<h1>Anomalies &amp; audit log</h1><h2>Record anomalies</h2>",
            "<table><tr><th>Key</th><th>Stored</th><th>Effective</th><th>Reasons</th><th>Last verified</th><th>Valid until</th><th>Changes</th></tr>"]
    for r in anomalies:
        body.append(f"<tr><td><a href='/job?key={urllib.parse.quote(r['key'])}'>{_esc(r['key'])}</a></td>"
                    f"<td>{_badge(r['status'])}</td><td>{_badge(r['effective'])}</td>"
                    f"<td>{_esc(', '.join(r['reasons']) if isinstance(r['reasons'], list) else r['reasons'])}</td>"
                    f"<td>{_esc(r['last_verified_at'])}</td><td>{_esc(r['valid_until'])}</td><td>{_esc(r['changes'])}</td></tr>")
    body.append("</table><h2>Review &amp; change history (latest 300)</h2>")
    body.append("<table><tr><th>At</th><th>Kind</th><th>Job key</th><th>Action / type</th><th>Before</th><th>After</th><th>Reason</th><th>Evidence</th></tr>")
    for e in entries:
        if e.get("kind") == "review":
            body.append(f"<tr><td>{_esc(e.get('at'))}</td><td>review</td><td>{_esc(e.get('job_key'))}</td>"
                        f"<td>{_esc(e.get('action'))}</td><td>{_esc(e.get('before_status'))}</td><td>{_esc(e.get('after_status'))}</td>"
                        f"<td>{_esc(e.get('reason'))}</td><td>{_esc(e.get('evidence'))}</td></tr>")
        else:
            body.append(f"<tr><td>{_esc(e.get('at'))}</td><td>change</td><td>{_esc(e.get('job_key'))}</td>"
                        f"<td>{_esc(e.get('type'))}{(':' + str(e.get('field'))) if e.get('field') else ''}</td>"
                        f"<td>{_esc(e.get('old') or e.get('from') or e.get('old_hash'))}</td>"
                        f"<td>{_esc(e.get('new') or e.get('to') or e.get('new_hash'))}</td>"
                        f"<td>{_esc(e.get('reason'))}</td><td>{_esc(e.get('operator'))}</td></tr>")
    body.append("</table>" + PAGE_FOOT)
    return "".join(body)


class Handler(BaseHTTPRequestHandler):
    server_version = "CompactIndexJobsAdmin/1.0"

    def log_message(self, fmt, *args):  # keep console quiet
        return

    def _host_ok(self):
        host = (self.headers.get("Host") or "").split(":")[0].lower()
        return host in ("127.0.0.1", "localhost", "[::1]")

    def _send(self, code, body, ctype="text/html; charset=utf-8", extra=None):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _redirect(self, location):
        self.send_response(303)
        self.send_header("Location", location)
        self.end_headers()

    def _read_form(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(min(length, 1_000_000)).decode("utf-8", errors="replace")
        parsed = urllib.parse.parse_qs(raw, keep_blank_values=True)
        return {k: v[0] if v else "" for k, v in parsed.items()}

    def do_GET(self):  # noqa: N802
        if not self._host_ok():
            return self._send(403, "localhost only")
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        cfg, store, sources_map = _load()
        now = models.utc_now()
        try:
            if parsed.path == "/":
                flash = qs.get("flash", [""])[0]
                error = qs.get("error", [""])[0]
                return self._send(200, _render_dashboard(store, now, cfg, flash, error))
            if parsed.path == "/jobs":
                view = qs.get("view", ["verified"])[0]
                q = qs.get("q", [""])[0]
                return self._send(200, _render_jobs(store, now, view, q))
            if parsed.path == "/job":
                key = qs.get("key", [""])[0]
                flash = qs.get("flash", [""])[0]
                error = qs.get("error", [""])[0]
                return self._send(200, _render_job(store, now, key, flash, error))
            if parsed.path == "/sources":
                return self._send(200, _render_sources(sources_map))
            if parsed.path == "/audit":
                return self._send(200, _render_audit(store, now))
            if parsed.path == "/evidence":
                rel = qs.get("path", [""])[0]
                full = _safe_evidence_path(rel)
                if not full or not os.path.isfile(full):
                    return self._send(404, "evidence not found")
                size = os.path.getsize(full)
                with open(full, "rb") as fh:
                    raw = fh.read(400_000)
                text = raw.decode("utf-8", errors="replace")
                head = (f"<html><head><meta charset='utf-8'><title>{_esc(rel)}</title></head><body>"
                        f"<p class='muted'>File: {_esc(rel)} ({size} bytes, first {len(raw)} bytes shown, raw escaped)</p>"
                        f"<pre>{_esc(text)}</pre></body></html>")
                return self._send(200, head)
            if parsed.path == "/export":
                fmt = qs.get("format", ["json"])[0]
                view = qs.get("view", ["all"])[0]
                records = []
                for key, rec in sorted(store["records"].items()):
                    eff = models.effective_status(rec, now)
                    if view != "all" and eff != view:
                        continue
                    row = {k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v)
                           for k, v in rec.items()}
                    row["effective_status"] = eff
                    records.append(row)
                if fmt == "csv":
                    buf = io.StringIO()
                    cols = sorted({k for r in records for k in r})
                    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
                    w.writeheader()
                    for r in records:
                        w.writerow(r)
                    return self._send(200, buf.getvalue(), "text/csv; charset=utf-8",
                                      {"Content-Disposition": "attachment; filename=jobs-export.csv"})
                return self._send(200, json.dumps({"exported_at": models.iso(now), "records": records},
                                                  ensure_ascii=False, indent=1), "application/json; charset=utf-8")
            return self._send(404, "not found")
        except Exception as e:  # noqa: BLE001
            return self._send(500, f"admin error: {type(e).__name__}: {e}")

    def do_POST(self):  # noqa: N802
        if not self._host_ok():
            return self._send(403, "localhost only")
        parsed = urllib.parse.urlparse(self.path)
        form = self._read_form()
        key = form.get("key", "")
        cfg, store, sources_map = _load()
        if parsed.path == "/action":
            action = form.get("action", "")
            reason = form.get("reason", "")
            evidence = form.get("evidence", "")
            ok, msg, rec = store_mod.manual_action(store, key, action, reason, operator="local-admin",
                                                   cfg=cfg, evidence_note=evidence)
            if ok:
                store_mod.save_store(store)
                sync = build_public_mod.sync_after_state_change(now=models.utc_now(), reason="manual_" + action)
                sync_msg = "published sync: ok" if sync.get("ok") else ("published sync failed (live read still enforced): " + str(sync.get("error") or sync.get("publish", {}).get("errors", "")))
                return self._redirect(f"/job?key={urllib.parse.quote(key)}&flash={urllib.parse.quote(msg + ' | ' + sync_msg)}")
            return self._redirect(f"/job?key={urllib.parse.quote(key)}&error={urllib.parse.quote(msg)}")
        if parsed.path == "/reverify":
            try:
                run_id = "admin-" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
                run_dir = collect_mod.make_run_dir(run_id)
                stats = http_client.Stats()
                now_dt = models.utc_now()
                results = collect_mod.reverify(store, sources_map, run_dir, stats, now_dt, only={key},
                                               log=None, sleep_ok=False)
                store_mod.save_store(store)
                config.save_sources(sources_map)
                build_public_mod.sync_after_state_change(now=now_dt, reason="admin_reverify")
                msg = json.dumps(results[0] if results else {"status": "no_target"}, ensure_ascii=False)
                return self._redirect(f"/job?key={urllib.parse.quote(key)}&flash={urllib.parse.quote(msg[:900])}")
            except Exception as e:  # noqa: BLE001
                return self._redirect(f"/job?key={urllib.parse.quote(key)}&error={urllib.parse.quote(str(e))}")
        return self._send(404, "not found")


def main(argv=None):
    ap = argparse.ArgumentParser(description="CompactIndex local jobs review console (127.0.0.1 only)")
    ap.add_argument("--port", type=int, default=int((config.load_config().get("admin") or {}).get("port", 8787)))
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args(argv)
    srv = ThreadingHTTPServer((HOST, args.port), Handler)
    url = f"http://{HOST}:{args.port}/"
    print(f"Local review console: {url} (localhost only, Ctrl+C to stop)")
    if not args.no_browser:
        threading.Thread(target=lambda: (time.sleep(0.4), webbrowser.open(url)), daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
