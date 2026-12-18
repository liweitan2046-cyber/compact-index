#!/usr/bin/env python3
"""Repeat targeted live re-checks until every curated job has official=ok and apply=ok.

Uses verify_live.py with RECHECK=<pending keys> and waits between passes so
rate-limited ATS endpoints (Workday CXS / apply pages) can recover.
"""
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import curated  # noqa: E402

JSONL = os.path.join(ROOT, "evidence", "live-check.jsonl")
SCRIPT = os.path.join(ROOT, "scripts", "verify_live.py")
MAX_PASSES = int(os.environ.get("MAX_PASSES", "10"))
WAIT = int(os.environ.get("WAIT_SECONDS", "60"))


def pending_keys():
    done = {}
    if os.path.exists(JSONL):
        for line in open(JSONL, encoding="utf-8"):
            try:
                r = json.loads(line)
                done[r["job_key"]] = r
            except Exception:
                pass
    out = []
    for (site, jid) in curated.VERIFIED:
        jk = f"{site}:{jid}"
        v = done.get(jk)
        if not v:
            out.append(jk)
            continue
        ok_off = bool((v.get("official") or {}).get("ok"))
        ap = v.get("apply") or {}
        ok_ap = bool(ap.get("ok")) or bool((ap.get("fallback") or {}).get("ok"))
        if not (ok_off and ok_ap):
            out.append(jk)
    return out


def main():
    for p in range(1, MAX_PASSES + 1):
        keys = pending_keys()
        print(f"=== pass {p}: {len(keys)} pending", flush=True)
        if not keys:
            print("ALL_OK", len(curated.VERIFIED), flush=True)
            return 0
        print("  ", keys, flush=True)
        env = dict(os.environ)
        env["RECHECK"] = ",".join(keys)
        env["SLEEP_WORKDAY"] = os.environ.get("SLEEP_WORKDAY", "15")
        log = os.path.join(ROOT, "evidence", "live-check.log")
        with open(log, "a", encoding="utf-8") as fh:
            subprocess.run([sys.executable, SCRIPT], env=env, stdout=fh, stderr=subprocess.STDOUT)
        left = pending_keys()
        if not left:
            print("ALL_OK after pass", p, flush=True)
            return 0
        print(f"  after pass {p}: {len(left)} still pending: {left}", flush=True)
        if p < MAX_PASSES:
            time.sleep(WAIT)
    print("STILL_PENDING", pending_keys(), flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
