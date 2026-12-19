# -*- coding: utf-8 -*-
"""Publish verified jobs and assemble the local same-origin bundle.

Outputs:
  data/jobs/published/remote-rn.json     (authoritative public snapshot, with rollback copy)
  site/jobs-dist/api/jobs/remote-rn      (static JSON snapshot for static hosting)
  site/jobs-dist/jobs/remote-rn/index.html
  site/jobs-dist/assets/jobs.js, jobs.css
  site/jobs-dist/_headers, manifest.json

The bundle is intentionally kept out of site/dist so the frozen 375-page /
374-URL baseline gates stay untouched in M5.1. Production wiring is a separate
authorized step (M5.2).
"""
import argparse
import hashlib
import json
import os
import shutil
import sys

from . import config, models, publish, store as store_mod

DEFAULT_BUNDLE = os.path.join(config.ROOT, "site", "jobs-dist")
STATIC_JOBS = os.path.join(config.ROOT, "site", "static", "jobs")


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def build_page(cfg):
    tpl_path = os.path.join(STATIC_JOBS, "index.template.html")
    tpl = open(tpl_path, encoding="utf-8").read()
    return (tpl.replace("__TTL_HOURS__", str(cfg.get("verification_ttl_hours", 48)))
               .replace("__REFRESH_MINUTES__", str(cfg.get("frontend_refresh_minutes", 5))))


def build_bundle(out_dir=None, now=None, degraded=False, cfg=None):
    cfg = cfg or config.load_config()
    out_dir = out_dir or DEFAULT_BUNDLE
    now = now or models.utc_now()
    store = store_mod.load_store()
    pub = publish.publish(store, now=now, out_dir=config.PUBLISHED_DIR, cfg=cfg, degraded=degraded,
                          store_path=config.STORE_PATH)
    if not pub.get("ok"):
        return {"ok": False, "error": pub.get("error") or "publish_failed", "publish": pub}
    snap = json.load(open(os.path.join(config.PUBLISHED_DIR, publish.PUBLIC_FILENAME), encoding="utf-8"))
    api_dir = os.path.join(out_dir, "api", "jobs")
    page_dir = os.path.join(out_dir, "jobs", "remote-rn")
    assets_dir = os.path.join(out_dir, "assets")
    for d in (api_dir, page_dir, assets_dir):
        os.makedirs(d, exist_ok=True)
    body = json.dumps(snap, ensure_ascii=False, separators=(",", ":"))
    for name in ("remote-rn", "remote-rn.json"):
        tmp = os.path.join(api_dir, name + ".tmp")
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(body)
        os.replace(tmp, os.path.join(api_dir, name))
    with open(os.path.join(page_dir, "index.html"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(build_page(cfg))
    for name in ("jobs-validity.js", "jobs.js", "jobs.css"):
        shutil.copy2(os.path.join(STATIC_JOBS, name), os.path.join(assets_dir, name))
    headers = (
        "/api/jobs/*\n"
        "  Content-Type: application/json; charset=utf-8\n"
        "  Cache-Control: no-store, must-revalidate\n"
        "  X-Content-Type-Options: nosniff\n"
        "  X-Robots-Tag: noindex, nofollow\n"
        "/jobs/remote-rn/*\n"
        "  Cache-Control: no-cache\n"
        "  X-Content-Type-Options: nosniff\n"
        "/assets/jobs-validity.js\n"
        "  Content-Type: application/javascript; charset=utf-8\n"
        "  Cache-Control: public, max-age=300\n"
        "/assets/jobs.js\n"
        "  Content-Type: application/javascript; charset=utf-8\n"
        "  Cache-Control: public, max-age=300\n"
        "/assets/jobs.css\n"
        "  Content-Type: text/css; charset=utf-8\n"
        "  Cache-Control: public, max-age=300\n"
    )
    with open(os.path.join(out_dir, "_headers"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(headers)
    manifest = {
        "generated_at": snap.get("generated_at"),
        "valid_until": snap.get("valid_until"),
        "status": snap.get("status"),
        "total": snap.get("total"),
        "employer_count": snap.get("employer_count"),
        "source_store_updated_at": store.get("updated_at"),
        "files": {},
    }
    for rel in ("api/jobs/remote-rn", "jobs/remote-rn/index.html", "assets/jobs-validity.js", "assets/jobs.js", "assets/jobs.css", "_headers"):
        p = os.path.join(out_dir, rel)
        manifest["files"][rel] = {"sha256": _sha256(p), "bytes": os.path.getsize(p)}
    with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=1)
    return {"ok": True, "bundle": out_dir, "publish": pub, "manifest": manifest}



def same_data_root(store_path=None, published_dir=None):
    store_path = store_path or config.STORE_PATH
    published_dir = published_dir or config.PUBLISHED_DIR
    data_root_from_store = os.path.dirname(os.path.dirname(os.path.abspath(store_path)))
    data_root_from_pub = os.path.dirname(os.path.abspath(published_dir))
    return os.path.normcase(data_root_from_store) == os.path.normcase(data_root_from_pub)


def sync_after_state_change(store=None, now=None, cfg=None, out_dir=None, bundle_dir=None, reason=""):
    """Automatically refresh published data + local bundle after a state change.

    Refuses to write when the configured store and published directory do not
    belong to the same data root (protects unrelated test/real directories).
    The read-time API does not depend on this succeeding: it always checks the
    live store + revocation ledger, so a failed sync can never revive a job.
    """
    cfg = cfg or config.load_config()
    now = now or models.utc_now()
    if not same_data_root():
        return {"ok": False, "error": "data_root_mismatch"}
    try:
        res = build_bundle(out_dir=bundle_dir or DEFAULT_BUNDLE, now=now, cfg=cfg)
        return res
    except Exception as e:  # noqa: BLE001 - admin action must still succeed
        return {"ok": False, "error": f"sync_exception:{type(e).__name__}:{e}"}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Publish verified jobs and build local public bundle")
    ap.add_argument("--out-dir", default=DEFAULT_BUNDLE)
    ap.add_argument("--now", default="")
    ap.add_argument("--degraded", action="store_true")
    args = ap.parse_args(argv)
    now = models.parse_utc(args.now) if args.now else models.utc_now()
    res = build_bundle(args.out_dir, now=now, degraded=args.degraded)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
