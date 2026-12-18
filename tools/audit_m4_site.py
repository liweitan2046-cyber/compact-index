#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""M4 A01 / A13 / A14 full-site URL and SEO audit.

Independent baseline: archived M0 production evidence in ``.tmp/v2/M0`` (374
sitemap URLs, archived HTML bodies, online sitemap/feed) plus a read-only
fetch of the current production site.  Candidate builds are read from
``.tmp/m4-preview/{off,sample,live}`` and served over the local same-origin
preview server (``tools.serve_m13``) so HTTP status codes are real.

Outputs:
  .tmp/m4-evidence/site-audit.json       full structured audit
  docs/M4/M4-URL-Audit.csv               377 rows (374 sitemap + jobs page + /jobs/ + random 404)

Usage: python -B -X utf8 tools/audit_m4_site.py
"""
from __future__ import annotations

import csv
import gzip
import html
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))

from tools import serve_m13  # noqa: E402

M0 = ROOT / ".tmp" / "v2" / "M0"
ONLINE = M0 / "online"
PREVIEW = ROOT / ".tmp" / "m4-preview"
EVID = ROOT / ".tmp" / "m4-evidence"
DOCS = ROOT / "docs" / "M4"
PROD = "https://compactindex.com"
TODAY = "2026-12-18"
ALLOWED_ADDED_PATTERNS = [
    re.compile(r"^/jobs/remote-rn/$"),
    re.compile(r"^/tools/checker/"),
    re.compile(r"^/method/#jobs-data$"),
    re.compile(r"^/states/[a-z-]+/$"),
    re.compile(r"^/compacts/[a-z-]+/(?:[a-z-]+/)?$"),
    re.compile(r"^/guides/california-rn-endorsement/$"),
    re.compile(r"^/dataset/$"),
    re.compile(r"^/terms/$"),
    re.compile(r"^/privacy/$"),
]


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def path_of(url: str) -> str:
    p = urllib.parse.urlparse(url).path or "/"
    return p


class PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self._in_title = False
        self.meta: dict[str, str] = {}
        self.canonical = ""
        self.robots = ""
        self.h1: list[str] = []
        self._in_h1 = False
        self._h1_buf = ""
        self.links: list[str] = []
        self.jsonld: list[str] = []
        self._in_jsonld = False
        self._ld_buf = ""
        self.imgs: list[dict] = []
        self.scripts: list[str] = []
        self.stylesheets: list[str] = []
        self.html_lang = ""
        self.has_header = False
        self.has_main = False
        self.has_footer = False
        self.has_skip = False
        self.meta_all: list[dict] = []
        self.labels = 0
        self.inputs = 0
        self.buttons = 0
        self.aria_live = 0
        self.selects = 0
        self.img_missing_alt = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        a = {k.lower(): (v if v is not None else "") for k, v in attrs}
        if tag == "html":
            self.html_lang = a.get("lang", "")
        elif tag == "title":
            self._in_title = True
        elif tag == "meta":
            self.meta_all.append(a)
            key = (a.get("name") or a.get("property") or "").lower()
            if key:
                self.meta[key] = a.get("content", "")
            if key == "robots":
                self.robots = a.get("content", "")
            if key == "viewport":
                pass
        elif tag == "link":
            rel = (a.get("rel") or "").lower()
            if "canonical" in rel.split():
                self.canonical = a.get("href", "")
            if "stylesheet" in rel.split():
                self.stylesheets.append(a.get("href", ""))
        elif tag == "h1":
            self._in_h1 = True
            self._h1_buf = ""
        elif tag == "a":
            href = a.get("href", "")
            self.links.append(href)
            if "skip" in (a.get("class", "") + " " + a.get("href", "")).lower() or href == "#main":
                self.has_skip = True
        elif tag == "header":
            self.has_header = True
        elif tag == "main":
            self.has_main = True
        elif tag == "footer":
            self.has_footer = True
        elif tag == "script":
            if "ld+json" in (a.get("type") or "").lower():
                self._in_jsonld = True
                self._ld_buf = ""
            elif a.get("src"):
                self.scripts.append(a["src"])
        elif tag == "img":
            self.imgs.append(a)
            if "alt" not in a:
                self.img_missing_alt += 1
        elif tag == "label":
            self.labels += 1
        elif tag == "input":
            self.inputs += 1
        elif tag == "select":
            self.selects += 1
        elif tag == "button":
            self.buttons += 1
        if "aria-live" in a:
            self.aria_live += 1

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "title":
            self._in_title = False
        elif tag == "h1":
            self._in_h1 = False
            self.h1.append(re.sub(r"\s+", " ", self._h1_buf).strip())
        elif tag == "script" and self._in_jsonld:
            self._in_jsonld = False
            self.jsonld.append(self._ld_buf.strip())

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self._in_h1:
            self._h1_buf += data
        if self._in_jsonld:
            self._ld_buf += data


def parse_page(text: str) -> dict:
    p = PageParser()
    try:
        p.feed(text)
    except Exception as exc:  # malformed markup is itself an audit finding
        return {"parse_error": str(exc)}
    ld_types: list[str] = []
    ld_errors = 0
    for raw in p.jsonld:
        try:
            obj = json.loads(raw)
        except Exception:
            ld_errors += 1
            continue
        items = obj if isinstance(obj, list) else obj.get("@graph", [obj]) if isinstance(obj, dict) else []
        for item in items:
            if isinstance(item, dict) and item.get("@type"):
                t = item["@type"]
                ld_types.extend(t if isinstance(t, list) else [t])
    internal = []
    for href in p.links:
        if not href or href.startswith(("mailto:", "tel:", "javascript:")):
            continue
        if href.startswith("#"):
            continue
        u = urllib.parse.urlparse(href)
        if u.scheme in ("http", "https"):
            if u.netloc == "compactindex.com":
                internal.append(u.path + (("?" + u.query) if u.query else "") + (("#" + u.fragment) if u.fragment else ""))
            continue
        if href.startswith("/"):
            internal.append(href)
    return {
        "title": re.sub(r"\s+", " ", html.unescape(p.title)).strip(),
        "description": p.meta.get("description", ""),
        "robots": p.robots,
        "canonical": p.canonical,
        "h1": p.h1,
        "h1_count": len(p.h1),
        "jsonld_types": sorted(set(ld_types)),
        "jsonld_errors": ld_errors,
        "links": p.links,
        "internal_paths": internal,
        "img_missing_alt": p.img_missing_alt,
        "img_count": len(p.imgs),
        "scripts": p.scripts,
        "stylesheets": p.stylesheets,
        "html_lang": p.html_lang,
        "has_skip": p.has_skip,
        "has_header": p.has_header,
        "has_main": p.has_main,
        "has_footer": p.has_footer,
        "meta": {k: v for k, v in p.meta.items() if k.startswith(("og:", "twitter:"))},
        "labels": p.labels,
        "inputs": p.inputs,
        "selects": p.selects,
        "buttons": p.buttons,
        "aria_live": p.aria_live,
        "html_len": len(text),
        "has_doctype": text.lstrip().lower().startswith("<!doctype html>"),
        "ends_html": "</html>" in text.lower(),
    }


def fetch(url: str, timeout: float = 20.0) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "CompactIndexM4Audit/1.0 (+read-only)"})
    started = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            code = resp.status
            ctype = resp.headers.get("Content-Type", "")
            final = resp.geturl()
            return {"status": code, "final": final, "content_type": ctype, "body": raw, "error": None,
                    "elapsed_ms": round((time.time() - started) * 1000, 1)}
    except urllib.error.HTTPError as exc:
        body = b""
        try:
            body = exc.read()
        except Exception:
            pass
        return {"status": exc.code, "final": url, "content_type": exc.headers.get("Content-Type", "") if exc.headers else "",
                "body": body, "error": None, "elapsed_ms": round((time.time() - started) * 1000, 1)}
    except Exception as exc:
        return {"status": 0, "final": url, "content_type": "", "body": b"", "error": str(exc),
                "elapsed_ms": round((time.time() - started) * 1000, 1)}


def read_local(dist: Path, path: str) -> bytes:
    rel = urllib.parse.unquote(path).lstrip("/")
    target = dist / rel
    if target.is_dir() or path.endswith("/"):
        target = target / "index.html"
    if target.is_file():
        return target.read_bytes()
    return b""


def internal_missing(dist: Path, internal_paths: list[str]) -> list[str]:
    missing = []
    for href in internal_paths:
        if href.startswith("/assets/"):
            p = href.split("?")[0].split("#")[0]
            if not (dist / p.lstrip("/")).is_file():
                missing.append(href)
            continue
        p = urllib.parse.urlparse(href).path
        if p.startswith("/api/"):
            continue
        target = dist / urllib.parse.unquote(p).lstrip("/")
        if p.endswith("/"):
            target = target / "index.html"
        if not target.is_file():
            missing.append(href)
    return sorted(set(missing))


def load_m0() -> dict:
    """Map URL -> {status, html, path} from archived production evidence."""
    out: dict = {}
    url_map = {}
    for url_file in (ONLINE / "bodies").glob("*.url.txt"):
        url = url_file.read_text(encoding="utf-8").strip()
        gz = url_file.with_name(url_file.name.replace(".url.txt", ".html.gz"))
        url_map[url] = gz
    for url, gz in url_map.items():
        try:
            body = gzip.open(gz, "rt", encoding="utf-8", errors="replace").read()
        except Exception:
            body = ""
        out[url] = {"html": body, "parsed": parse_page(body) if body else None}
    return out


def load_sitemap_urls(xml_path_or_text: str | Path) -> list[str]:
    text = xml_path_or_text if isinstance(xml_path_or_text, str) and "<urlset" in xml_path_or_text else Path(xml_path_or_text).read_text(encoding="utf-8")
    return re.findall(r"<loc>([^<]+)</loc>", text)


def load_sitemap_lastmods(xml_text: str) -> dict[str, str]:
    out = {}
    for block in re.findall(r"<url>(.*?)</url>", xml_text, re.S):
        loc = re.search(r"<loc>([^<]+)</loc>", block)
        lm = re.search(r"<lastmod>([^<]+)</lastmod>", block)
        if loc:
            out[loc.group(1)] = lm.group(1) if lm else ""
    return out


def launch(mode: str):
    dist = PREVIEW / mode
    srv, th, base = serve_m13.start_server(dist)
    srv.handle_error = lambda *a, **k: None
    return srv, th, base


def main() -> int:
    EVID.mkdir(parents=True, exist_ok=True)
    DOCS.mkdir(parents=True, exist_ok=True)
    started = time.time()

    m0_sitemap = load_sitemap_urls(ONLINE / "sitemap-online.xml")
    m0_paths = [path_of(u) for u in m0_sitemap]
    assert len(m0_sitemap) == 374, len(m0_sitemap)
    m0 = load_m0()
    m0_lastmods = load_sitemap_lastmods((ONLINE / "sitemap-online.xml").read_text(encoding="utf-8"))
    print(f"[m0] sitemap={len(m0_sitemap)} archived_bodies={len(m0)}", flush=True)

    # ---- production live (read-only) ------------------------------------
    prod_cache = EVID / "prod-live.json"
    prod_meta = {}
    prod_results: dict[str, dict] = {}
    if prod_cache.exists() and "--refresh-prod" not in sys.argv:
        cached = json.loads(prod_cache.read_text(encoding="utf-8"))
        for name, path in [("sitemap", "/sitemap.xml"), ("robots", "/robots.txt"), ("feed", "/changes/feed.xml"), ("llms", "/llms.txt")]:
            text = fetch(PROD + path, timeout=20)["body"].decode("utf-8", "replace")
            prod_meta[name] = {"status": 200, "text": text, "error": None}
        prod_results = cached.get("results", {})
        print("[prod] reusing cached 374 URL results; meta refreshed", flush=True)
    else:
        print("[prod] fetching sitemap/robots/feed/llms + 374 URLs ...", flush=True)
        for name, path in [("sitemap", "/sitemap.xml"), ("robots", "/robots.txt"), ("feed", "/changes/feed.xml"), ("llms", "/llms.txt")]:
            r = fetch(PROD + path, timeout=20)
            prod_meta[name] = {"status": r["status"], "text": r["body"].decode("utf-8", "replace"), "error": r["error"]}

    def fetch_prod(url: str):
        r = fetch(url, timeout=20)
        body = r["body"].decode("utf-8", "replace") if r["status"] == 200 else ""
        parsed = parse_page(body) if body else None
        return url, {
            "status": r["status"], "final": r["final"], "error": r["error"], "elapsed_ms": r["elapsed_ms"],
            "parsed": {k: parsed[k] for k in ("title", "description", "robots", "canonical", "h1", "h1_count", "jsonld_types", "robots")} if parsed else None,
        }

    if not prod_results:
        with ThreadPoolExecutor(max_workers=12) as pool:
            futs = [pool.submit(fetch_prod, u) for u in m0_sitemap]
            for fut in as_completed(futs):
                url, res = fut.result()
                prod_results[url] = res
        prod_cache.write_text(json.dumps({
            "generated_at": now_iso(),
            "meta": {k: {"status": v["status"], "error": v["error"], "len": len(v["text"])} for k, v in prod_meta.items()},
            "results": prod_results,
        }, ensure_ascii=False, indent=1), encoding="utf-8")
    prod_ok = sum(1 for v in prod_results.values() if v["status"] == 200)
    print(f"[prod] fetched={len(prod_results)} status200={prod_ok}", flush=True)

    # ---- candidate local servers + crawls --------------------------------
    modes = ["off", "sample", "live"]
    sitemaps = {}
    lastmods = {}
    mode_results: dict[str, dict] = {}
    for mode in modes:
        dist = PREVIEW / mode
        xml = (dist / "sitemap.xml").read_text(encoding="utf-8")
        urls = load_sitemap_urls(xml)
        sitemaps[mode] = urls
        lastmods[mode] = load_sitemap_lastmods(xml)
        srv, th, base = launch(mode)
        try:
            def crawl(path: str):
                r = fetch(base + path, timeout=15)
                body = r["body"].decode("utf-8", "replace") if r["body"] else ""
                parsed = parse_page(body) if (r["status"] == 200 and "html" in r["content_type"]) else None
                return {
                    "path": path, "status": r["status"], "final_path": urllib.parse.urlparse(r["final"]).path,
                    "content_type": r["content_type"], "elapsed_ms": r["elapsed_ms"], "error": r["error"],
                    "parsed": parsed,
                }
            paths = [path_of(u) for u in m0_sitemap]
            extra = ["/jobs/remote-rn/", "/jobs/", "/m4-nonexistent-path-404-check/"]
            results = {}
            with ThreadPoolExecutor(max_workers=12) as pool:
                futs = [pool.submit(crawl, p) for p in paths + extra]
                for fut in as_completed(futs):
                    res = fut.result()
                    results[res["path"]] = res
            # job page only in sample/live; off /jobs/remote-rn/ is expected 404
            mode_results[mode] = results
            print(f"[{mode}] crawled={len(results)} html_pages={sum(1 for p in (PREVIEW / mode).rglob('*.html'))}", flush=True)
        finally:
            try:
                srv.shutdown(); srv.server_close()
            except Exception:
                pass

    # ---- structural checks ----------------------------------------------
    def seo_checks(mode: str) -> dict:
        dist = PREVIEW / mode
        res = mode_results[mode]
        html_files = sorted(p for p in dist.rglob("*.html"))
        pages = {}
        for f in html_files:
            rel = "/" + f.relative_to(dist).as_posix()
            if rel.endswith("/index.html"):
                rel = rel[: -len("index.html")]
            pages[rel] = parse_page(f.read_text(encoding="utf-8"))
        titles: dict[str, list[str]] = {}
        descs: dict[str, list[str]] = {}
        for p, d in pages.items():
            titles.setdefault(d["title"], []).append(p)
            descs.setdefault(d["description"], []).append(p)
        sitemap_urls = sitemaps[mode]
        noindex = sorted(p for p, d in pages.items() if "noindex" in d["robots"].lower())
        h1_bad = sorted(p for p, d in pages.items() if d["h1_count"] != 1)
        canon_bad = sorted(p for p, d in pages.items() if p != "/404.html" and d["canonical"] != PROD + p)
        missing_desc = sorted(p for p, d in pages.items() if not d["description"] and p != "/404.html")
        missing_title = sorted(p for p, d in pages.items() if not d["title"])
        ld_bad = sorted(p for p, d in pages.items() if d["jsonld_errors"])
        jobposting_pages = sorted(p for p, d in pages.items() if "JobPosting" in d["jsonld_types"])
        dataset_pages = sorted(p for p, d in pages.items() if "Dataset" in d["jsonld_types"])
        faq_pages = sorted(p for p, d in pages.items() if "FAQPage" in d["jsonld_types"])
        breadcrumb_pages = sorted(p for p, d in pages.items() if "BreadcrumbList" in d["jsonld_types"])
        og_missing = sorted(p for p, d in pages.items() if p not in ("/404.html",) and not all(k in d["meta"] for k in ("og:title", "og:description", "og:url", "og:type", "twitter:card")))
        img_alt_missing = {p: d["img_missing_alt"] for p, d in pages.items() if d["img_missing_alt"]}
        sitemap_set = set(path_of(u) for u in sitemap_urls)
        in_sitemap_noindex = sorted(sitemap_set & set(noindex))
        not_in_sitemap = sorted(p for p in pages if p not in sitemap_set and p not in ("/404.html", "/jobs/remote-rn/"))
        missing_internal = {}
        for p, d in pages.items():
            miss = internal_missing(dist, d["internal_paths"])
            if miss:
                missing_internal[p] = miss
        lastmod_changed = sorted(u for u in sitemap_urls if lastmods[mode].get(u) != m0_lastmods.get(u))
        lastmod_future = sorted(u for u, lm in lastmods[mode].items() if lm > TODAY)
        robots_txt = (dist / "robots.txt").read_text(encoding="utf-8")
        disallow_jobs = bool(re.search(r"(?im)^\s*Disallow:\s*/jobs", robots_txt))
        allow_present = bool(re.search(r"(?im)^\s*Allow:\s*/\s*$", robots_txt))
        llms = (dist / "llms.txt").read_text(encoding="utf-8")
        feed = (dist / "changes/feed.xml").read_text(encoding="utf-8")
        return {
            "html_files": len(html_files),
            "html_files_expected": 375 if mode == "off" else 376,
            "sitemap_urls": len(sitemap_urls),
            "sitemap_loc_set_matches_paths": sorted(sitemap_set) == sorted(set(path_of(u) for u in m0_sitemap)),
            "sitemap_has_jobs_page": "/jobs/remote-rn/" in sitemap_set,
            "duplicate_titles": {k: v for k, v in titles.items() if len(v) > 1},
            "duplicate_descriptions": {k: v for k, v in descs.items() if len(v) > 1},
            "noindex_pages": noindex,
            "h1_not_1": h1_bad,
            "canonical_not_self": canon_bad,
            "missing_description": missing_desc,
            "missing_title": missing_title,
            "jsonld_parse_errors": ld_bad,
            "jobposting_pages": jobposting_pages,
            "dataset_pages": dataset_pages,
            "faq_page_count": len(faq_pages),
            "breadcrumb_page_count": len(breadcrumb_pages),
            "og_twitter_missing": og_missing,
            "images_missing_alt": img_alt_missing,
            "sitemap_noindex_overlap": in_sitemap_noindex,
            "pages_not_in_sitemap_except_expected": not_in_sitemap,
            "missing_internal_links": missing_internal,
            "lastmod_changed_vs_m0_count": len(lastmod_changed),
            "lastmod_changed_vs_m0": lastmod_changed,
            "lastmod_future": lastmod_future,
            "robots_disallow_jobs": disallow_jobs,
            "robots_allow_root": allow_present,
            "feed_entries": len(re.findall(r"<entry", feed)),
            "llms_has_jobs_section": "jobs" in llms.lower() and ("job listings" in llms.lower() or "remote rn" in llms.lower()),
            "llms_len": len(llms),
            "scripts_referenced": sorted({s for d in pages.values() for s in d["scripts"]}),
            "external_script_hosts": sorted({urllib.parse.urlparse(s).netloc for d in pages.values() for s in d["scripts"] if s.startswith("http")}),
        }

    seo = {m: seo_checks(m) for m in modes}
    print("[seo] done", flush=True)

    # ---- per-URL comparison ----------------------------------------------
    rows = []
    aggregate = {
        "candidate_status": {m: {"200": 0, "other": []} for m in modes},
        "m0_compare": {"title_same": 0, "title_diff": [], "desc_same": 0, "desc_diff": [],
                       "canonical_same": 0, "robots_same": 0, "robots_diff": [],
                       "links_removed": {}, "links_added": {}, "unapproved_added": {}},
        "candidate_mode_diff": {"title": [], "desc": [], "canonical": [], "robots": []},
        "prod_live": {"status_200": 0, "status_other": [], "errors": [], "title_diff_vs_m0": [], "prod_sitemap_same": None},
    }
    m0_by_path = {path_of(u): {"url": u, **v} for u, v in m0.items()}
    for url in m0_sitemap:
        path = path_of(url)
        m0p = m0_by_path.get(path, {})
        m0_parsed = (m0p.get("parsed") or {})
        row = {"url": url, "page_type": "", "in_sitemap": "yes", "m0_status": m0p.get("status", "archived")}
        prow = prod_results.get(url, {})
        row["prod_live_status"] = prow.get("status", 0)
        if prow.get("status") == 200:
            aggregate["prod_live"]["status_200"] += 1
        elif prow:
            aggregate["prod_live"]["status_other"].append({"url": url, "status": prow.get("status"), "error": prow.get("error")})
        cand_parsed = {}
        for mode in modes:
            r = mode_results[mode].get(path, {})
            st = r.get("status", 0)
            row[f"{mode}_status"] = st
            if st == 200:
                aggregate["candidate_status"][mode]["200"] += 1
            else:
                aggregate["candidate_status"][mode]["other"].append({"path": path, "status": st, "error": r.get("error")})
            if st == 200 and r.get("parsed"):
                cand_parsed[mode] = r["parsed"]
        s = cand_parsed.get("sample") or {}
        row["sample_title"] = s.get("title", "")
        row["sample_h1_count"] = s.get("h1_count", "")
        row["sample_canonical"] = s.get("canonical", "")
        row["sample_robots"] = s.get("robots", "")
        # M0 vs candidate sample
        row["m0_title_same"] = "yes" if s.get("title") == m0_parsed.get("title") else "no"
        row["m0_desc_same"] = "yes" if s.get("description") == m0_parsed.get("description") else "no"
        row["m0_canonical_same"] = "yes" if s.get("canonical") == m0_parsed.get("canonical") else "no"
        row["m0_robots_same"] = "yes" if (s.get("robots") or "") == (m0_parsed.get("robots") or "") else "no"
        for key, field in [("title_same", "title"), ("desc_same", "description")]:
            if row[f"m0_{'title' if key == 'title_same' else 'desc'}_same"] == "yes":
                aggregate["m0_compare"][key] += 1
            else:
                aggregate["m0_compare"][f"{'title' if key == 'title_same' else 'desc'}_diff"].append(
                    {"url": url, "m0": m0_parsed.get(field, ""), "candidate": s.get(field, "")})
        if row["m0_canonical_same"] == "yes":
            aggregate["m0_compare"]["canonical_same"] += 1
        if row["m0_robots_same"] == "yes":
            aggregate["m0_compare"]["robots_same"] += 1
        else:
            aggregate["m0_compare"]["robots_diff"].append({"url": url, "m0": m0_parsed.get("robots", ""), "candidate": s.get("robots", "")})
        # mode consistency of head fields
        offp = cand_parsed.get("off") or {}
        livep = cand_parsed.get("live") or {}
        for field in ("title", "description", "canonical", "robots"):
            vals = {offp.get(field), s.get(field), livep.get(field)}
            if len(vals) > 1:
                agg_key = {"description": "desc"}.get(field, field)
                aggregate["candidate_mode_diff"][agg_key].append({"url": url, "values": list(vals)})
        # link diffs vs M0 (internal href only)
        def norm_links(parsed):
            out = set()
            for href in parsed.get("internal_paths") or []:
                out.add(href.split("#")[0] if "#" not in href or not href.startswith("/method/") else href)
            return out
        m0_links = norm_links(m0_parsed)
        cur_links = norm_links(s)
        removed = sorted(m0_links - cur_links)
        added = sorted(cur_links - m0_links)
        unapproved = [a for a in added if not any(p.match(a) for p in ALLOWED_ADDED_PATTERNS)]
        if removed:
            aggregate["m0_compare"]["links_removed"][path] = removed
        if added:
            aggregate["m0_compare"]["links_added"][path] = added
        if unapproved:
            aggregate["m0_compare"]["unapproved_added"][path] = unapproved
        row["links_removed_vs_m0"] = len(removed)
        row["links_added_vs_m0"] = len(added)
        row["added_links_approved"] = "yes" if not unapproved else "no:" + ";".join(unapproved[:3])
        # candidate local structural checks from sample HTTP response
        r_sample = mode_results["sample"].get(path, {})
        sp = r_sample.get("parsed") or {}
        row["missing_internal_links"] = len(internal_missing(PREVIEW / "sample", sp.get("internal_paths", []))) if sp else ""
        soft404 = "no"
        if st_ok := (r_sample.get("status") == 200):
            body_len = sp.get("html_len", 0)
            title_l = sp.get("title", "").lower()
            if body_len < 600 or "page not found" in title_l or "404" in title_l:
                soft404 = "yes"
        row["soft404"] = soft404
        row["template_ok"] = "yes" if (sp.get("has_doctype") and sp.get("ends_html") and sp.get("has_header") and sp.get("has_main") and sp.get("has_footer") and sp.get("html_lang") == "en-US") else "no"
        # page type
        if path == "/":
            row["page_type"] = "home"
        elif path == "/tools/checker/":
            row["page_type"] = "checker"
        elif path == "/compacts/":
            row["page_type"] = "compacts_index"
        elif re.match(r"^/compacts/[a-z-]+/$", path):
            row["page_type"] = "compact"
        elif path == "/states/":
            row["page_type"] = "states_index"
        elif re.match(r"^/states/[a-z-]+/$", path):
            row["page_type"] = "state"
        elif re.match(r"^/compacts/[a-z-]+/[a-z-]+/$", path):
            row["page_type"] = "detail"
        elif path == "/guides/california-rn-endorsement/":
            row["page_type"] = "guide"
        elif path == "/pricing/":
            row["page_type"] = "pricing"
        elif path == "/dataset/":
            row["page_type"] = "dataset"
        else:
            row["page_type"] = path.strip("/").split("/")[0] or "home"
        row["notes"] = ""
        rows.append(row)

    # extra rows: jobs page (sample/live) + /jobs/ 404 + random 404
    for extra_path, label in [("/jobs/remote-rn/", "jobs_entry"), ("/jobs/", "jobs_empty_dir"), ("/m4-nonexistent-path-404-check/", "random_404")]:
        row = {"url": PROD + extra_path, "page_type": label, "in_sitemap": "no", "m0_status": "absent"}
        for mode in modes:
            r = mode_results[mode].get(extra_path, {})
            st = r.get("status", 0)
            row[f"{mode}_status"] = st
            if mode == "sample":
                sp = r.get("parsed") or {}
                row["sample_title"] = sp.get("title", "")
                row["sample_h1_count"] = sp.get("h1_count", "")
                row["sample_canonical"] = sp.get("canonical", "")
                row["sample_robots"] = sp.get("robots", "")
                row["soft404"] = "yes" if (st == 200 and ("page not found" in sp.get("title", "").lower() or sp.get("html_len", 0) < 600)) else "no"
                row["template_ok"] = "yes" if (sp.get("has_doctype") and sp.get("ends_html") and sp.get("has_main")) else ("n/a-404" if st == 404 else "no")
                row["missing_internal_links"] = len(internal_missing(PREVIEW / "sample", sp.get("internal_paths", []))) if sp else ("n/a" if st == 404 else "")
        row.setdefault("sample_title", "")
        row.setdefault("sample_h1_count", "")
        row.setdefault("sample_canonical", "")
        row.setdefault("sample_robots", "")
        row["prod_live_status"] = ""
        row["m0_title_same"] = "n/a"
        row["m0_desc_same"] = "n/a"
        row["m0_canonical_same"] = "n/a"
        row["m0_robots_same"] = "n/a"
        row["links_removed_vs_m0"] = ""
        row["links_added_vs_m0"] = ""
        row["added_links_approved"] = ""
        row["soft404"] = row.get("soft404", "")
        row["template_ok"] = row.get("template_ok", "")
        row["missing_internal_links"] = row.get("missing_internal_links", "")
        rows.append(row)

    # ---- write CSV -------------------------------------------------------
    cols = ["url", "page_type", "in_sitemap", "off_status", "sample_status", "live_status", "prod_live_status", "m0_status",
            "sample_title", "sample_h1_count", "sample_canonical", "sample_robots",
            "m0_title_same", "m0_desc_same", "m0_canonical_same", "m0_robots_same",
            "links_removed_vs_m0", "links_added_vs_m0", "added_links_approved", "missing_internal_links",
            "soft404", "template_ok", "notes"]
    csv_path = DOCS / "M4-URL-Audit.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)

    # ---- summary ---------------------------------------------------------
    summary = {
        "generated_at": now_iso(),
        "duration_s": round(time.time() - started, 1),
        "baseline": {
            "m0_sitemap_urls": len(m0_sitemap),
            "m0_archived_bodies": len(m0),
            "prod_live": {
                "status_200": aggregate["prod_live"]["status_200"],
                "status_other": aggregate["prod_live"]["status_other"],
                "sitemap_status": prod_meta["sitemap"]["status"],
                "sitemap_urls": len(load_sitemap_urls(prod_meta["sitemap"]["text"])) if prod_meta["sitemap"]["status"] == 200 else 0,
                "prod_sitemap_loc_set_matches_m0": sorted(set(load_sitemap_urls(prod_meta["sitemap"]["text"]))) == sorted(m0_sitemap) if prod_meta["sitemap"]["status"] == 200 else False,
                "sitemap_bytes_same_as_m0": prod_meta["sitemap"]["text"] == (ONLINE / "sitemap-online.xml").read_text(encoding="utf-8") if prod_meta["sitemap"]["status"] == 200 else False,
                "robots_bytes_same_as_m0": prod_meta["robots"]["text"] == (ONLINE / "robots-online.txt").read_text(encoding="utf-8") if prod_meta["robots"]["status"] == 200 and (ONLINE / "robots-online.txt").exists() else None,
                "feed_bytes_same_as_m0": prod_meta["feed"]["text"] == (ONLINE / "feed-online.xml").read_text(encoding="utf-8") if prod_meta["feed"]["status"] == 200 and (ONLINE / "feed-online.xml").exists() else None,
            },
        },
        "candidate": {
            "sitemap_urls": {m: len(sitemaps[m]) for m in modes},
            "url_set_equals_m0": {m: sorted(sitemaps[m]) == sorted(m0_sitemap) for m in modes},
            "status": aggregate["candidate_status"],
            "seo": seo,
        },
        "compare": aggregate["m0_compare"],
        "mode_diff": aggregate["candidate_mode_diff"],
        "extra_paths": {
            p: {m: {"status": mode_results[m].get(p, {}).get("status"),
                    "robots": (mode_results[m].get(p, {}).get("parsed") or {}).get("robots"),
                    "h1_count": (mode_results[m].get(p, {}).get("parsed") or {}).get("h1_count"),
                    "title": (mode_results[m].get(p, {}).get("parsed") or {}).get("title")}
                for m in modes}
            for p in ["/jobs/remote-rn/", "/jobs/", "/m4-nonexistent-path-404-check/"]
        },
        "rows_total": len(rows),
    }
    (EVID / "site-audit.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    (EVID / "prod-live.json").write_text(json.dumps({
        "generated_at": now_iso(),
        "meta": {k: {"status": v["status"], "error": v["error"], "len": len(v["text"])} for k, v in prod_meta.items()},
        "results": prod_results,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("candidate", "compare", "extra_paths", "rows_total")}, ensure_ascii=False, indent=1)[:4000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
