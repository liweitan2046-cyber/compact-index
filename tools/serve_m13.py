# -*- coding: utf-8 -*-
"""Local same-origin preview server for the M1.3 homepage and jobs API.

Serves a built static site (``site/dist`` or any ``COMPACT_DIST_DIR``) together
with the M5.1.1 read-time public API ``/api/jobs/remote-rn`` so the homepage
live jobs block can be verified against the real API contract on 127.0.0.1.

The API is computed at request time from ``<data-dir>/published`` plus
``<data-dir>/store/jobs.json`` (when present) with ``public_api.public_response``,
so the current clock (or ``--now``) re-filters every job by valid_until, the
48h TTL, the latest store state and the revocation ledger.

Usage:
  python -m tools.serve_m13 --dist site/dist --port 8788
  python -m tools.serve_m13 --dist .tmp/m13-preview/live --data-dir data/jobs --port 8788
  python -m tools.serve_m13 --mode error            # ?state=error|empty|normal also works

127.0.0.1 / localhost Host header only.
"""
import argparse
import json
import mimetypes
import os
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .jobs import config, models, public_api

HOST = "127.0.0.1"
ROOT = Path(config.ROOT)

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".xml": "application/xml; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".jsonl": "application/x-ndjson; charset=utf-8",
}


def make_handler(dist_dir, data_dir=None, fixed_now=None, default_mode="normal"):
    """Return a request handler class bound to the given dist + data directories."""
    dist = Path(dist_dir).resolve()
    data = Path(data_dir).resolve() if data_dir else (ROOT / "data" / "jobs").resolve()
    pub_dir = data / "published"
    store_file = data / "store" / "jobs.json"

    class Handler(BaseHTTPRequestHandler):
        server_version = "CompactIndexM13Local/1.0"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # noqa: N802
            return

        def _send(self, code, body, ctype, extra=None, head_only=False):
            payload = body.encode("utf-8") if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("X-Content-Type-Options", "nosniff")
            for key, value in (extra or {}).items():
                self.send_header(key, value)
            self.end_headers()
            if not head_only:
                self.wfile.write(payload)

        def _host_ok(self):
            host = (self.headers.get("Host") or "").split(":")[0].lower()
            return host in ("127.0.0.1", "localhost", "[::1]")

        def _api(self, qs, head_only=False):
            state = qs.get("state", [default_mode])[0]
            mode = None if state in ("normal", "ok", "") else state
            now = fixed_now or models.utc_now()
            store_path = str(store_file) if store_file.is_file() else None
            code, headers, payload = public_api.public_response(
                str(pub_dir), now=now, cfg=config.load_config(), mode=mode,
                store_path=store_path)
            body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
            return self._send(code, body, "application/json; charset=utf-8", headers, head_only=head_only)

        def _static(self, path, head_only=False):
            rel = urllib.parse.unquote(path).lstrip("/")
            target = (dist / rel).resolve()
            try:
                target.relative_to(dist)
            except ValueError:
                return self._send(403, "forbidden", "text/plain; charset=utf-8", head_only=head_only)
            if target.is_dir():
                target = target / "index.html"
            if not target.is_file():
                not_found = dist / "404.html"
                if not_found.is_file():
                    body = not_found.read_bytes()
                    return self._send(404, body, "text/html; charset=utf-8", {"Cache-Control": "no-store"}, head_only=head_only)
                return self._send(404, "not found", "text/plain; charset=utf-8", head_only=head_only)
            ctype = CONTENT_TYPES.get(target.suffix.lower()) or mimetypes.guess_type(str(target))[0] or "application/octet-stream"
            if target.suffix.lower() == ".html":
                cache = "no-cache"
            elif target.suffix.lower() in (".js", ".css", ".svg", ".png"):
                cache = "public, max-age=300"
            else:
                cache = "public, max-age=60"
            return self._send(200, target.read_bytes(), ctype, {"Cache-Control": cache}, head_only=head_only)

        def do_GET(self):  # noqa: N802
            if not self._host_ok():
                return self._send(403, "localhost only", "text/plain; charset=utf-8")
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            path = parsed.path
            if path in ("/api/jobs/remote-rn", "/api/jobs/remote-rn/", "/api/jobs/remote-rn.json"):
                return self._api(qs)
            if path == "/healthz":
                return self._send(200, "ok", "text/plain; charset=utf-8")
            return self._static(path)

        def do_HEAD(self):  # noqa: N802
            if not self._host_ok():
                return self._send(403, "localhost only", "text/plain; charset=utf-8", head_only=True)
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            if parsed.path in ("/api/jobs/remote-rn", "/api/jobs/remote-rn/", "/api/jobs/remote-rn.json"):
                return self._api(qs, head_only=True)
            return self._static(parsed.path, head_only=True)

    Handler.dist_dir = str(dist)
    Handler.data_dir = str(data)
    return Handler


def start_server(dist_dir, data_dir=None, fixed_now=None, default_mode="normal", port=0):
    """Start a threaded local server in the background; returns (server, thread, base_url)."""
    handler = make_handler(dist_dir, data_dir=data_dir, fixed_now=fixed_now, default_mode=default_mode)
    srv = ThreadingHTTPServer((HOST, port), handler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    return srv, thread, f"http://{HOST}:{srv.server_address[1]}"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Local M1.3 homepage + jobs API preview server (127.0.0.1)")
    ap.add_argument("--dist", default=str(ROOT / "site" / "dist"))
    ap.add_argument("--data-dir", default=str(ROOT / "data" / "jobs"))
    ap.add_argument("--port", type=int, default=8788)
    ap.add_argument("--mode", default="normal", choices=["normal", "empty", "error"])
    ap.add_argument("--now", default="", help="fixed UTC clock for deterministic expiry tests")
    args = ap.parse_args(argv)
    fixed_now = models.parse_utc(args.now) if args.now else None
    handler = make_handler(args.dist, data_dir=args.data_dir, fixed_now=fixed_now, default_mode=args.mode)
    srv = ThreadingHTTPServer((HOST, args.port), handler)
    print(f"M1.3 local preview: http://{HOST}:{args.port}/ (dist={Path(args.dist).resolve()})")
    print(f"Jobs API: http://{HOST}:{args.port}/api/jobs/remote-rn (data={Path(args.data_dir).resolve()}, mode={args.mode})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
