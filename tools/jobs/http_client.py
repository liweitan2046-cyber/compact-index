# -*- coding: utf-8 -*-
"""Minimal stdlib HTTP client with redirect-chain recording.

Rules (M5.1 section 7.2):
  * original HTTP status is always kept, including 429/403;
  * retries are limited and never mask the original status;
  * no captcha/login/access-control bypass; only public GET/POST endpoints;
  * every request is counted for structured run logs.
"""
import http.cookiejar
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def headers_for(url, accept="html", extra=None):
    h = {
        "User-Agent": UA,
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "identity",
    }
    if accept == "json":
        h["Accept"] = "application/json, text/plain, */*"
    else:
        h["Accept"] = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
    host = urllib.parse.urlparse(url).netloc.lower()
    if "myworkdayjobs.com" in host:
        h["Origin"] = "https://" + host
        h["Referer"] = "https://" + host + "/"
    if extra:
        h.update(extra)
    return h


class Stats:
    """Thread-safe request counters (Sprint 2A per-host concurrency)."""

    def __init__(self):
        self._lock = threading.Lock()
        self.requests = 0
        self.http_429 = 0
        self.http_403 = 0
        self.network_errors = 0
        self.by_host = {}

    def record(self, res):
        host = urllib.parse.urlparse(res.get("requested_url") or "").netloc.lower()
        st = res.get("http_status")
        with self._lock:
            self.requests += 1
            b = self.by_host.setdefault(host, {"requests": 0, "429": 0, "network_errors": 0})
            b["requests"] += 1
            if st == 429:
                self.http_429 += 1
                b["429"] += 1
            if st == 403:
                self.http_403 += 1
            if st is None:
                self.network_errors += 1
                b["network_errors"] += 1

    def as_dict(self):
        with self._lock:
            return {"requests": self.requests, "http_429": self.http_429,
                    "http_403": self.http_403, "network_errors": self.network_errors,
                    "by_host": {k: dict(v) for k, v in self.by_host.items()}}


def fetch_once(url, accept="html", method="GET", data=None, timeout=30,
               max_bytes=2_500_000, opener=None):
    """One logical request (following redirects manually); records the chain."""
    if opener is None:
        opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()), NoRedirect())
    res = {
        "requested_url": url, "url": url, "final_url": url, "redirects": [],
        "http_status": None, "body": "", "body_bytes": 0, "error": None,
        "fetched_at": now_iso(), "rate_limited": False, "elapsed_ms": 0,
    }
    t0 = time.time()
    cur = url
    body_bytes = data
    for _hop in range(9):
        extra = None
        if body_bytes is not None and method in ("POST", "PUT", "PATCH"):
            # Workday CXS rejects POST bodies without an explicit JSON content type (HTTP 500).
            extra = {"Content-Type": "application/json"}
        h = headers_for(cur, accept, extra=extra)
        req = urllib.request.Request(cur, headers=h, data=body_bytes, method=method)
        try:
            with opener.open(req, timeout=timeout) as r:
                raw = r.read(max_bytes)
                res.update({"http_status": r.status, "final_url": r.geturl(),
                            "url": cur, "body": raw.decode("utf-8", "replace"),
                            "body_bytes": len(raw)})
                break
        except urllib.error.HTTPError as e:
            loc = e.headers.get("Location") if e.headers else None
            if e.code in (301, 302, 303, 307, 308) and loc:
                nxt = urllib.parse.urljoin(cur, loc)
                res["redirects"].append({"status": e.code, "from": cur, "to": nxt})
                try:
                    e.read(20000)
                except Exception:
                    pass
                cur = nxt
                body_bytes = None if e.code in (301, 302, 303) else body_bytes
                method = "GET" if e.code in (301, 302, 303) else method
                continue
            try:
                raw = e.read(min(max_bytes, 500000))
            except Exception:
                raw = b""
            res.update({"http_status": e.code, "final_url": cur, "url": cur,
                        "body": raw.decode("utf-8", "replace"), "body_bytes": len(raw)})
            if e.code == 429:
                res["rate_limited"] = True
            break
        except Exception as e:  # noqa: BLE001 - network errors are recorded
            res.update({"http_status": None, "final_url": cur, "url": cur,
                        "error": f"{type(e).__name__}: {e}"})
            break
    res["elapsed_ms"] = int((time.time() - t0) * 1000)
    return res


def fetch_retry(url, accept="html", retries=2, delays=(5, 10), timeout=30,
                method="GET", data=None, opener=None):
    """Retry transient failures only (429/5xx/network); keep all attempts."""
    attempts = []
    out = None
    body_bytes = data
    for i in range(retries + 1):
        r = fetch_once(url, accept=accept, method=method, data=body_bytes,
                       timeout=timeout, opener=opener)
        attempts.append({"http_status": r["http_status"], "error": r["error"],
                         "final_url": r["final_url"], "fetched_at": r["fetched_at"]})
        out = r
        transient = (r["http_status"] in (429, 500, 502, 503, 504) or r["http_status"] is None)
        if r["http_status"] == 200 or not transient or i >= retries:
            break
        time.sleep(delays[min(i, len(delays) - 1)])
    out["attempts"] = attempts
    return out


def fetch_json(url, timeout=30, retries=1, delays=(4,), headers=None, method="GET", payload=None):
    data = None
    extra = dict(headers or {})
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        extra.setdefault("Content-Type", "application/json")
    r = fetch_retry(url, accept="json", retries=retries, delays=delays, timeout=timeout,
                    method=method, data=data)
    # pass extra headers through a dedicated single attempt loop when needed
    if extra and r.get("http_status") != 200:
        for i in range(retries + 1):
            req = urllib.request.Request(url, headers={**headers_for(url, "json"), **extra},
                                         data=data, method=method)
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    raw = resp.read(2_500_000)
                    r.update({"http_status": resp.status, "final_url": resp.geturl(),
                              "body": raw.decode("utf-8", "replace"), "body_bytes": len(raw),
                              "error": None})
                    break
            except urllib.error.HTTPError as e:
                raw = e.read(500000) if hasattr(e, "read") else b""
                r.update({"http_status": e.code, "body": raw.decode("utf-8", "replace"),
                          "body_bytes": len(raw)})
                if e.code != 429 and e.code < 500:
                    break
            except Exception as e:  # noqa: BLE001
                r.update({"http_status": None, "error": f"{type(e).__name__}: {e}"})
            if i < retries:
                time.sleep(delays[min(i, len(delays) - 1)])
    try:
        r["json"] = json.loads(r.get("body") or "null")
    except Exception:
        r["json"] = None
    return r
