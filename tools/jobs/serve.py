# -*- coding: utf-8 -*-
"""Local same-origin verification server for /api/jobs/remote-rn and /jobs/remote-rn/.

127.0.0.1 only. The API is computed at request time from data/jobs/published
with public_api.public_response, so the current wall clock (or --now for
deterministic tests) re-filters every job by valid_until and the 48h TTL.

Usage:
  python -m tools.jobs.serve --port 8788
  python -m tools.jobs.serve --port 8788 --mode empty
  python -m tools.jobs.serve --port 8788 --mode error
Query override for local testing only: ?state=empty|error|normal
"""
import argparse
import json
import os
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import build_public, config, models, public_api

HOST = "127.0.0.1"
BUNDLE = build_public.DEFAULT_BUNDLE


class Handler(BaseHTTPRequestHandler):
    server_version = "CompactIndexJobsLocal/1.0"
    mode = "normal"
    fixed_now = None

    def log_message(self, fmt, *args):
        return

    def _send(self, code, body, ctype, extra=None):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _host_ok(self):
        host = (self.headers.get("Host") or "").split(":")[0].lower()
        return host in ("127.0.0.1", "localhost", "[::1]")

    def do_GET(self):  # noqa: N802
        if not self._host_ok():
            return self._send(403, "localhost only", "text/plain; charset=utf-8")
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        path = parsed.path
        cfg = config.load_config()
        if path in ("/api/jobs/remote-rn", "/api/jobs/remote-rn/", "/api/jobs/remote-rn.json"):
            state = qs.get("state", [self.mode])[0]
            mode = None if state in ("normal", "ok", "") else state
            now = self.fixed_now or models.utc_now()
            code, headers, payload = public_api.public_response(config.PUBLISHED_DIR, now=now, cfg=cfg, mode=mode)
            body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
            return self._send(code, body, "application/json; charset=utf-8", headers)
        if path in ("/jobs/remote-rn", "/jobs/remote-rn/"):
            page = os.path.join(BUNDLE, "jobs", "remote-rn", "index.html")
            if not os.path.isfile(page):
                body = build_public.build_page(cfg)
            else:
                body = open(page, encoding="utf-8").read()
            return self._send(200, body, "text/html; charset=utf-8", {"Cache-Control": "no-cache"})
        if path == "/assets/jobs-validity.js":
            p = os.path.join(BUNDLE, "assets", "jobs-validity.js")
            if not os.path.isfile(p):
                p = os.path.join(config.ROOT, "site", "static", "jobs", "jobs-validity.js")
            return self._send(200, open(p, "rb").read(), "application/javascript; charset=utf-8",
                              {"Cache-Control": "public, max-age=300"})
        if path == "/assets/jobs.js":
            p = os.path.join(BUNDLE, "assets", "jobs.js")
            if not os.path.isfile(p):
                p = os.path.join(config.ROOT, "site", "static", "jobs", "jobs.js")
            return self._send(200, open(p, "rb").read(), "application/javascript; charset=utf-8",
                              {"Cache-Control": "public, max-age=300"})
        if path == "/assets/jobs.css":
            p = os.path.join(BUNDLE, "assets", "jobs.css")
            if not os.path.isfile(p):
                p = os.path.join(config.ROOT, "site", "static", "jobs", "jobs.css")
            return self._send(200, open(p, "rb").read(), "text/css; charset=utf-8",
                              {"Cache-Control": "public, max-age=300"})
        if path == "/healthz":
            return self._send(200, "ok", "text/plain; charset=utf-8")
        return self._send(404, "not found", "text/plain; charset=utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Local jobs same-origin verification server (127.0.0.1)")
    ap.add_argument("--port", type=int, default=8788)
    ap.add_argument("--mode", default="normal", choices=["normal", "empty", "error"])
    ap.add_argument("--now", default="", help="fixed UTC clock for deterministic expiry tests")
    args = ap.parse_args(argv)
    Handler.mode = args.mode
    Handler.fixed_now = models.parse_utc(args.now) if args.now else None
    srv = ThreadingHTTPServer((HOST, args.port), Handler)
    print(f"Local jobs server: http://{HOST}:{args.port}/jobs/remote-rn/ (mode={args.mode})")
    print(f"API: http://{HOST}:{args.port}/api/jobs/remote-rn")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
