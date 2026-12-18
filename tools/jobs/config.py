# -*- coding: utf-8 -*-
"""Configuration loader for the job data system."""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA_DIR = os.path.join(ROOT, "data", "jobs")
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
SOURCES_PATH = os.path.join(DATA_DIR, "sources.json")
STORE_DIR = os.path.join(DATA_DIR, "store")
STORE_PATH = os.path.join(STORE_DIR, "jobs.json")
PUBLISHED_DIR = os.path.join(DATA_DIR, "published")
LOGS_DIR = os.path.join(DATA_DIR, "logs")
SNAPSHOTS_DIR = os.path.join(DATA_DIR, "snapshots")
AUDIT_DIR = os.path.join(DATA_DIR, "audit")
CANDIDATES_DIR = os.path.join(DATA_DIR, "candidates")
REVIEWS_PATH = os.path.join(AUDIT_DIR, "reviews.jsonl")
M51_EVIDENCE = os.path.join(ROOT, "research", "rn-supply", "evidence", "m51")


def load_config(path=None):
    with open(path or CONFIG_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def load_sources(path=None):
    with open(path or SOURCES_PATH, encoding="utf-8") as fh:
        data = json.load(fh)
    return {s["employer_id"]: s for s in data["sources"]}, data


def save_sources(sources, path=None):
    path = path or SOURCES_PATH
    data = {"generated_at": _now_iso(), "source_count": len(sources),
            "sources": [sources[k] for k in sorted(sources)]}
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _now_iso():
    import time
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
