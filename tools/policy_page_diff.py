"""Read-only page-diff helpers for policy freshness audits (stdlib only)."""
from __future__ import annotations
import hashlib, json, re
from pathlib import Path
from typing import Any
UNTRUSTED_MARKERS = ("just a moment","attention required","checking your browser","cf-browser-verification","request rejected","the requested url was rejected","access denied","403 forbidden")
POLICY_RE = re.compile(r"compact|enacted|effective|active|implementing|legislation|bill|fee|\$\d+|2026|2027|2028|states?|jurisdictions?|endorsement|reciprocity|multistate|privilege|license|licensure|board|commission|renewal|application", re.I)
_NOISE_RE = re.compile(r"^(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}[-/]\d{1,2}[-/]\d{1,2}|copyright\b.*|©.*|all rights reserved.*|.*\bpage views?\b.*|.*\bvisitors?\b.*|\d{4})$", re.I)
def is_untrusted_body(text: str) -> bool:
    t = (text or "").strip()
    return len(t) < 400 or any(m in t.lower() for m in UNTRUSTED_MARKERS)
def extract_policy_lines(text: str) -> list[str]:
    parts = []
    for chunk in re.split(r"[\r\n]+", text or ""):
        parts.extend(re.split(r"(?<=[.!?])\s+", chunk))
    out, seen = [], set()
    for p in parts:
        line = " ".join(p.split()).strip(" \t-•|")
        if len(line) < 25 or _NOISE_RE.match(line) or re.fullmatch(r"[\d\s,./:-]+", line):
            continue
        if line not in seen:
            seen.add(line); out.append(line)
        if len(out) >= 400: break
    return out
def diff_page(key, text, prev_fp, today):
    if is_untrusted_body(text):
        return None, prev_fp
    lines = extract_policy_lines(text)
    new_fp = {"hash": hashlib.sha256("\n".join(lines).encode()).hexdigest(), "lines": lines, "length": len(text or ""), "updated": today}
    if not prev_fp:
        return None, new_fp
    prev = prev_fp.get("lines", [])
    added = [l for l in lines if l not in set(prev)]
    removed = [l for l in prev if l not in set(lines)]
    prev_len = prev_fp.get("length") or 1
    len_delta_pct = round(abs(len(text or "") - prev_len) / prev_len * 100, 2)
    hits = sum(1 for l in added + removed if POLICY_RE.search(l))
    if len_delta_pct >= 12 or hits >= 2:
        return {"key": key, "raw_file": key, "url": key, "level": "P2", "kind": "page_changed", "len_delta_pct": len_delta_pct, "added": added[:3], "removed": removed[:3]}, new_fp
    return None, new_fp
def collect_page_changes(bodies, baseline, today):
    changes, new_baseline = [], dict(baseline or {})
    for key, text in bodies.items():
        change, fp = diff_page(key, text, new_baseline.get(key), today)
        if fp is not None: new_baseline[key] = fp
        if change: changes.append(change)
    return changes, new_baseline
def load_baseline(path):
    p = Path(path)
    if not p.exists(): return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8")); return d if isinstance(d, dict) else {}
    except Exception: return {}
def save_baseline(path, baseline):
    p = Path(path); p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(baseline, ensure_ascii=False, indent=1), encoding="utf-8")
