#!/usr/bin/env python3
"""Read-only semi-monthly policy freshness audit. Never writes data/ or .tmp/raw/."""
from __future__ import annotations
import argparse, ast, hashlib, json, re, sys, tempfile, time
from datetime import date, datetime, timezone
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))
from tools.policy_page_diff import collect_page_changes, is_untrusted_body, load_baseline, save_baseline
DATA_FILES = ["compacts.json", "compact-states.json", "endorsements.json", "changes.json"]
TRACKED_EVENTS = [
    {"id": "psypact-fee-2027", "date": "2027-01-01", "title": "PSYPACT APIT/TAP fee change effective", "source": "data/compacts.json"},
    {"id": "imlc-nm-2027", "date": "2027-01-01", "title": "New Mexico begins processing IMLC applications", "source": "data/changes.json"},
    {"id": "psypact-ia-2027", "date": "2027-07-01", "title": "PSYPACT Iowa effective", "source": "data/changes.json"},
    {"id": "psypact-la-2028", "date": "2028-01-01", "title": "PSYPACT Louisiana effective", "source": "data/changes.json"},
]
def _load(name, root=ROOT): return json.loads((root / "data" / name).read_text(encoding="utf-8"))
def _walk(obj):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values(): yield from _walk(v)
    elif isinstance(obj, list):
        for v in obj: yield from _walk(v)
def collect_events(today, root=ROOT):
    events = [dict(e) for e in TRACKED_EVENTS]
    seen = {(e["date"], e["id"].split("-")[0]) for e in events}
    try:
        for c in _load("changes.json", root).get("changes", []):
            d = c.get("date") or ""
            if d >= "2027-01-01" and (d, c.get("compact_slug") or "") not in seen:
                events.append({"id": c.get("id", d), "date": d, "title": c.get("title", ""), "source": "data/changes.json"})
                seen.add((d, c.get("compact_slug") or ""))
    except Exception: pass
    for e in events:
        days = (date.fromisoformat(e["date"]) - today).days
        e["days_left"] = days
        if days <= 0: e.update(level="P0", kind="expired_or_effective")
        elif days <= 15: e.update(level="P1", kind="upcoming_soon")
        elif days <= 31: e.update(level="watch", kind="watch")
        else: e.update(level="scheduled", kind="scheduled")
    return sorted(events, key=lambda e: (e["date"], e["id"]))
def review_audit(today, window=45, root=ROOT):
    groups = {}
    for name in DATA_FILES:
        try: data = _load(name, root)
        except Exception: continue
        for rec in _walk(data):
            checked = rec.get("checked_at")
            if not checked: continue
            if rec.get("raw_file") or rec.get("source_url"):
                key = (rec.get("raw_file") or "", rec.get("source_url") or "")
            else:
                key = (rec.get("name") or rec.get("title") or name, rec.get("official_home_url") or "(metadata)")
            g = groups.setdefault(key, {"raw_file": key[0], "source_url": key[1], "checked_at": checked, "records": 0})
            g["records"] += 1
            if checked < g["checked_at"]: g["checked_at"] = checked
    overdue, due_soon = [], []
    for g in groups.values():
        age = (today - date.fromisoformat(g["checked_at"])).days
        g = {**g, "age_days": age, "days_left": window - age}
        if age > window: overdue.append({**g, "level": "P1", "kind": "review_overdue"})
        elif window - age <= 15: due_soon.append({**g, "level": "P2", "kind": "review_due_soon"})
    return {"overdue": sorted(overdue, key=lambda x: -x["age_days"]), "due_soon": sorted(due_soon, key=lambda x: x["days_left"]), "groups": len(groups)}
def load_sources(root=ROOT):
    tree = ast.parse((root / "tools" / "fetch_official.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", "") == "SOURCES": return ast.literal_eval(node.value)
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "SOURCES" for t in node.targets): return ast.literal_eval(node.value)
    return []
def quotes_by_raw(root=ROOT):
    from tools.verify_quotes import iter_quotes
    out = {}
    for name in DATA_FILES:
        try: data = _load(name, root)
        except Exception: continue
        for _p, rec in iter_quotes(data):
            if rec.get("raw_file") and rec.get("verbatim_quote"): out.setdefault(rec["raw_file"], []).append(rec)
    return out
def _snippet(text_norm, quote_norm):
    words = [w for w in re.findall(r"[A-Za-z0-9$]+", quote_norm) if len(w) > 3]
    best, best_score, low = 0, -1, text_norm.lower()
    for w in words[:12]:
        idx = low.find(w.lower())
        if idx >= 0:
            score = sum(1 for x in words if x.lower() in low[max(0, idx-130):idx+130])
            if score > best_score: best, best_score = idx, score
    return text_norm[max(0, best-110):max(0, best-110)+260]
def check_source(source, quotes, fetch):
    from tools.verify_quotes import normalize_ws
    base = {"raw_file": source["raw_file"], "url": source["url"], "method": source.get("method")}
    try: status, text = fetch(source)
    except Exception as exc: return {**base, "status": "unchecked", "level": "P2", "kind": "unchecked", "error": str(exc)[:200]}
    if status in (404, 410): return {**base, "status": "dead_source", "level": "P0", "kind": "dead_source", "http_status": status}
    if status == 403 or status >= 500 or is_untrusted_body(text or ""): return {**base, "status": "unchecked", "level": "P2", "kind": "unchecked", "http_status": status}
    text_norm = normalize_ws(text or ""); missing = []
    for q in quotes:
        qn = normalize_ws(q["verbatim_quote"])
        if qn and qn not in text_norm: missing.append({"quote": q["verbatim_quote"][:200], "snippet": _snippet(text_norm, qn)})
    if missing: return {**base, "status": "quote_mismatch", "level": "P0", "kind": "quote_mismatch", "http_status": status, "missing": missing, "body": text}
    return {**base, "status": "ok", "level": "ok", "kind": "ok", "http_status": status, "body": text}
def real_fetch(source):
    from tools import fetch_official as fo
    method, kind, url = source.get("method"), source.get("kind", "html"), source.get("fetch_url") or source["url"]
    if method == "datawrapper":
        csv_url, _v = fo.resolve_datawrapper_csv(source["url"])
        status, _f, _c, text, _b = fo.http_get(csv_url); return status, text
    status, _f, _c, text, content = fo.http_get(url)
    if kind == "pdf" and status == 200:
        with tempfile.TemporaryDirectory() as td: return status, fo.pdf_to_text(content, Path(td) / "doc.pdf")
    if kind == "html" and status == 200: return status, fo.html_to_text(text)
    return status, text
def run_audit(mode="offline", today=None, window=45, page_fp_file=None, include_cdp=False, fetch=None, root=ROOT):
    today = today or datetime.now(timezone.utc).date(); started = time.time()
    events = collect_events(today, root); review = review_audit(today, window, root)
    sources = load_sources(root); cdp = [s for s in sources if s.get("method") == "cdp"]
    manual = [] if include_cdp else [{"raw_file": s["raw_file"], "url": s["url"], "compact": s.get("compact")} for s in cdp]
    results, page_changes = [], []
    if mode == "full":
        using_default_fetch = fetch is None
        fetch = fetch or real_fetch; quotes = quotes_by_raw(root); bodies = {}; url_by_raw = {}
        def _collect(fetch_fn):
            for s in sources:
                if s.get("method") == "cdp" and not include_cdp: continue
                r = check_source(s, quotes.get(s["raw_file"], []), fetch_fn); body = r.pop("body", None)
                if body and r["status"] in ("ok", "quote_mismatch"):
                    bodies[s["raw_file"]] = body; url_by_raw[s["raw_file"]] = s["url"]
                results.append(r)
        if include_cdp and using_default_fetch:
            from tools import fetch_official as fo
            with fo.ChromeSession() as session:
                def fetch_with_cdp(source, _fo=fo, _session=session):
                    if source.get("method") == "cdp":
                        result = _fo.cdp_fetch(source.get("fetch_url") or source["url"], _session.port)
                        html = result.get("html", "") if isinstance(result, dict) else str(result or "")
                        return 200, _fo.html_to_text(html)
                    return real_fetch(source)
                _collect(fetch_with_cdp)
        else:
            _collect(fetch)
        if page_fp_file:
            page_changes, new_baseline = collect_page_changes(bodies, load_baseline(page_fp_file), today.isoformat())
            for c in page_changes:
                c["raw_file"] = c.get("raw_file") or c.get("key")
                c["url"] = url_by_raw.get(c["raw_file"], c.get("url"))
            save_baseline(page_fp_file, new_baseline)
    actionable = [f"{e['level']}:{e['kind']}:{e['id']}:{e['date']}" for e in events if e["level"] in ("P0", "P1")]
    actionable += [f"P1:review_overdue:{g['raw_file']}:{g['source_url']}" for g in review["overdue"]]
    actionable += [f"P0:{r['kind']}:{r['raw_file']}" for r in results if r["level"] == "P0"]
    actionable += [f"P2:page_changed:{c.get('raw_file') or c.get('key') or c['url']}" for c in page_changes]
    counts = {k: sum(1 for r in results if r["status"] == k) for k in ("ok", "quote_mismatch", "dead_source", "unchecked")}
    return {"mode": mode, "today": today.isoformat(), "events": events, "review": review, "sources_total": len(sources),
            "manual_browser_queue": manual, "results": results, "counts": counts, "page_changes": page_changes,
            "has_actionable_alerts": bool(actionable),
            "alert_fingerprint": hashlib.sha256("\n".join(sorted(actionable)).encode()).hexdigest()[:16],
            "elapsed_seconds": round(time.time() - started, 2)}
def render_md(report):
    lines = [f"# Policy Freshness Audit {report['today']} ({report['mode']})", "",
             f"Actionable: {report['has_actionable_alerts']} · fingerprint `{report['alert_fingerprint']}`", "", "## Events"]
    lines += [f"- [{e['level']}] {e['date']} ({e['days_left']}d) {e['title']} ({e['source']})" for e in report["events"]]
    lines += ["", "## Review overdue"] + ([f"- [P1] {g['raw_file']} {g['source_url']} age {g['age_days']}d x{g['records']}" for g in report["review"]["overdue"]] or ["- none"])
    lines += ["", "## Source checks", f"- counts: {report['counts']}"]
    for r in report["results"]:
        if r["status"] != "ok":
            lines.append(f"- [{r['level']}] {r['status']} {r['raw_file']} {r['url']}")
            for m in r.get("missing", [])[:3]: lines.append(f"  - missing: {m['quote']}\n  - snippet: {m['snippet']}")
    lines += ["", "## Page changes"]
    if report["page_changes"]:
        for c in report["page_changes"]:
            lines.append(f"- [P2] {c.get('raw_file') or c.get('key') or ''} {c['url']} delta {c['len_delta_pct']}%")
            for line in c.get("added", [])[:3]: lines.append(f"  - added: {line[:180]}")
            for line in c.get("removed", [])[:3]: lines.append(f"  - removed: {line[:180]}")
    else:
        lines.append("- none")
    lines += ["", f"## Manual browser queue ({len(report['manual_browser_queue'])} CDP sources)"]
    lines += [f"- {m['raw_file']} {m['url']}" for m in report["manual_browser_queue"]]
    lines += ["", "Local recheck: `python tools/fetch_official.py` then `python tools/verify_quotes.py`", ""]
    return "\n".join(lines)
def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["offline", "full"], default="offline"); ap.add_argument("--today")
    ap.add_argument("--review-window-days", type=int, default=45)
    ap.add_argument("--json-out"); ap.add_argument("--md-out"); ap.add_argument("--page-fp-file")
    ap.add_argument("--include-cdp", action="store_true"); a = ap.parse_args(argv)
    report = run_audit(a.mode, date.fromisoformat(a.today) if a.today else None, a.review_window_days, a.page_fp_file, a.include_cdp)
    if a.json_out:
        Path(a.json_out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.json_out).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    if a.md_out:
        Path(a.md_out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.md_out).write_text(render_md(report), encoding="utf-8")
    print(json.dumps({"has_actionable_alerts": report["has_actionable_alerts"], "alert_fingerprint": report["alert_fingerprint"], "counts": report["counts"], "manual_queue": len(report["manual_browser_queue"])}, ensure_ascii=False))
    return 0
if __name__ == "__main__": raise SystemExit(main())
