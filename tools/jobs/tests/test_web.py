# -*- coding: utf-8 -*-
"""M5.1 web-layer tests: publish bundle, local same-origin API server, admin console,
public field whitelist / leak checks, frontend JS harness."""
import hashlib
import http.client
import json
import os
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

from tools.jobs import admin, build_public, config, models, publish, public_api, serve, store as store_mod
from tools.jobs.tests.helpers import T0, iso_after, make_record, make_store


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        h.update(fh.read())
    return h.hexdigest()


class WebBase(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = self._td.name
        self.store_path = os.path.join(self.tmp, "store.json")
        self.pub_dir = os.path.join(self.tmp, "published")
        os.makedirs(self.pub_dir, exist_ok=True)
        self.sources_path = os.path.join(self.tmp, "sources.json")
        self.reviews_path = os.path.join(self.tmp, "reviews.jsonl")
        with open(self.sources_path, "w", encoding="utf-8") as fh:
            json.dump({"generated_at": T0, "source_count": 1, "sources": [
                {"employer_id": "centene", "employer_name": "Centene", "status": "active",
                 "ats_platform": "workday_phenom", "automatable": True, "last_success_at": T0,
                 "last_failure_at": None, "consecutive_failures": 0, "last_error": None,
                 "verified_jobs": 1, "official_careers_url": "https://jobs.centene.com/",
                 "fetch": {"mode": "workday_phenom"}}]}, fh)
        self.rec = make_record(lv=T0)
        self.pending = make_record(jid="1679594", lv=T0, status="pending", valid_until="",
                                   pending_reason_codes=["missing_rn_evidence", "schema_invalid"],
                                   verification_errors=["missing_rn_evidence", "schema_invalid"],
                                   review_reason="Needs evidence recheck")
        store_mod.save_store(make_store(self.rec, self.pending), self.store_path)


class BundleAndApi(WebBase):
    def _build(self, now=T0):
        with mock.patch.object(config, "STORE_PATH", self.store_path), \
             mock.patch.object(config, "PUBLISHED_DIR", self.pub_dir):
            return build_public.build_bundle(out_dir=os.path.join(self.tmp, "bundle"),
                                             now=models.parse_utc(now))

    def test_bundle_build_and_manifest(self):
        res = self._build()
        self.assertTrue(res["ok"], msg=res)
        bundle = os.path.join(self.tmp, "bundle")
        for rel in ("api/jobs/remote-rn", "api/jobs/remote-rn.json", "jobs/remote-rn/index.html",
                    "assets/jobs.js", "assets/jobs.css", "_headers", "manifest.json"):
            self.assertTrue(os.path.exists(os.path.join(bundle, rel)), msg=f"missing {rel}")
        manifest = res["manifest"]
        for rel, info in manifest["files"].items():
            self.assertEqual(info["sha256"], sha256(os.path.join(bundle, rel)))
        page = open(os.path.join(bundle, "jobs/remote-rn/index.html"), encoding="utf-8").read()
        self.assertIn("ttlHours: 48", page)
        self.assertIn("refreshMinutes: 5", page)
        self.assertIn("/assets/jobs.js", page)
        self.assertIn("noscript", page)
        api = json.load(open(os.path.join(bundle, "api/jobs/remote-rn"), encoding="utf-8"))
        self.assertEqual(api["total"], 1)
        self.assertEqual(api["jobs"][0]["source_job_id"], "1676761")
        headers = open(os.path.join(bundle, "_headers"), encoding="utf-8").read()
        # M5.1.1: static API copies are not edge-cached (revocation consistency first)
        self.assertIn("no-store, must-revalidate", headers)

    def test_public_payload_whitelist_no_internal_leak(self):
        self._build()
        api = json.load(open(os.path.join(self.pub_dir, publish.PUBLIC_FILENAME), encoding="utf-8"))
        cfg = config.load_config()
        allowed = set(cfg["public_fields"])
        forbidden = set(cfg["forbidden_public_keys"])
        for j in api["jobs"]:
            self.assertEqual(set(j.keys()), allowed)
            self.assertFalse(set(j.keys()) & forbidden)
        raw = json.dumps(api, ensure_ascii=False)
        for bad in ("review_reason", "evidence_path", "verification_errors", "change_history",
                    "pending_reason", "synthetic verified fixture", "research/rn-supply",
                    "operator", "allowed_hosts"):
            self.assertNotIn(bad, raw)
        self.assertNotIn("1679594", raw)  # pending record never published

    def test_xss_and_unsafe_url_blocked_at_publish(self):
        bad = make_record(jid="9999999", lv=T0, title="<script>alert(1)</script> Nurse")
        out = os.path.join(self.tmp, "xss")
        p = publish.publish(make_store(bad), now=models.parse_utc(T0), out_dir=out)
        self.assertTrue(p["ok"])
        self.assertNotIn("<script", json.dumps(p["payload"]))
        bad2 = make_record(jid="9999998", lv=T0, canonical_url="javascript:alert(1)")
        p2 = publish.publish(make_store(bad2), now=models.parse_utc(T0), out_dir=out)
        # invalid URL fails field compliance -> skipped, payload empty but valid
        self.assertTrue(p2["ok"])
        self.assertEqual(p2["payload"]["total"], 0)
        # a payload that somehow contains unsafe text is rejected by validate_payload
        payload = json.loads(json.dumps(p["payload"]))
        payload["jobs"][0]["title"] = "<script>alert(1)</script>"
        errs = publish.validate_payload(payload, config.load_config())
        self.assertTrue(any("unsafe_text" in e for e in errs))

    def test_local_api_server_normal_empty_error_and_expiry(self):
        self._build()
        srv = ThreadingHTTPServer(("127.0.0.1", 0), serve.Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        with mock.patch.object(config, "PUBLISHED_DIR", self.pub_dir), \
             mock.patch.object(serve, "BUNDLE", os.path.join(self.tmp, "bundle")), \
             mock.patch.object(serve.Handler, "mode", "normal"), \
             mock.patch.object(serve.Handler, "fixed_now", models.parse_utc(T0)):
            t.start()
            try:
                base = f"http://127.0.0.1:{port}"
                with urllib.request.urlopen(base + "/api/jobs/remote-rn") as r:
                    self.assertEqual(r.status, 200)
                    self.assertIn("must-revalidate", r.headers.get("Cache-Control", ""))
                    data = json.loads(r.read().decode("utf-8"))
                self.assertEqual(data["status"], "ok")
                self.assertEqual(data["total"], 1)
                for k in ("generated_at", "valid_until", "status", "total", "employer_count", "jobs"):
                    self.assertIn(k, data)
                with urllib.request.urlopen(base + "/jobs/remote-rn/") as r:
                    page = r.read().decode("utf-8")
                    self.assertIn("jobs-list", page)
                with urllib.request.urlopen(base + "/assets/jobs.js") as r:
                    self.assertEqual(r.status, 200)
                with urllib.request.urlopen(base + "/api/jobs/remote-rn?state=empty") as r:
                    d2 = json.loads(r.read().decode("utf-8"))
                self.assertEqual(d2["status"], "empty")
                self.assertEqual(d2["total"], 0)
                try:
                    urllib.request.urlopen(base + "/api/jobs/remote-rn?state=error")
                    self.fail("expected 503")
                except urllib.error.HTTPError as e:
                    self.assertEqual(e.code, 503)
                    d3 = json.loads(e.read().decode("utf-8"))
                    self.assertEqual(d3["status"], "unavailable")
                    self.assertEqual(d3["jobs"], [])
                # after 48h the same published file yields zero jobs (read-time expiry)
                serve.Handler.fixed_now = models.parse_utc(iso_after(T0, hours=48))
                with urllib.request.urlopen(base + "/api/jobs/remote-rn") as r:
                    d4 = json.loads(r.read().decode("utf-8"))
                self.assertEqual(d4["total"], 0)
                self.assertEqual(d4["status"], "empty")
                # non-localhost Host header refused
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request("GET", "/api/jobs/remote-rn", headers={"Host": "evil.example"})
                resp = conn.getresponse()
                self.assertEqual(resp.status, 403)
                conn.close()
            finally:
                srv.shutdown()
                srv.server_close()
                t.join(timeout=3)


class AdminConsole(WebBase):
    def _start(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), admin.Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        return srv, port, t

    def test_admin_renders_all_sections(self):
        with mock.patch.object(config, "STORE_PATH", self.store_path), \
             mock.patch.object(config, "SOURCES_PATH", self.sources_path), \
             mock.patch.object(config, "REVIEWS_PATH", self.reviews_path):
            cfg, store, sources_map = admin._load()
            now = models.parse_utc(T0)
            dash = admin._render_dashboard(store, now, cfg)
            self.assertIn("Dashboard", dash)
            self.assertIn("centene:1676761", dash)
            v = admin._render_jobs(store, now, "verified")
            self.assertIn("centene:1676761", v)
            self.assertNotIn("centene:1679594", v)
            p = admin._render_jobs(store, now, "pending")
            self.assertIn("centene:1679594", p)
            self.assertIn("missing_rn_evidence", p)
            j = admin._render_job(store, now, "centene:1679594")
            for token in ("Pending / review reasons", "missing_rn_evidence", "Manual actions",
                          "confirm", "reject", "close", "archive", "reopen", "Re-verify now",
                          "Raw evidence files", "Change history", "Evidence quotes"):
                self.assertIn(token, j, msg=f"missing {token}")
            s = admin._render_sources(sources_map)
            self.assertIn("Centene", s)
            self.assertIn("workday_phenom", s)
            a = admin._render_audit(store, now)
            self.assertIn("centene:1679594", a)

    def test_admin_evidence_path_guard(self):
        self.assertIsNone(admin._safe_evidence_path("../../etc/passwd"))
        self.assertIsNone(admin._safe_evidence_path("research/rn-supply/evidence/../../../secret.txt"))
        self.assertIsNone(admin._safe_evidence_path("data/jobs/config.json"))
        p = admin._safe_evidence_path("research/rn-supply/evidence/m51/x/official/a.html")
        self.assertTrue(p and p.replace("\\", "/").endswith("research/rn-supply/evidence/m51/x/official/a.html"))

    def test_admin_http_actions_and_export(self):
        srv, port, t = self._start()
        base = f"http://127.0.0.1:{port}"
        with mock.patch.object(config, "STORE_PATH", self.store_path), \
             mock.patch.object(config, "SOURCES_PATH", self.sources_path), \
             mock.patch.object(config, "REVIEWS_PATH", self.reviews_path), \
             mock.patch.object(models, "utc_now", return_value=models.parse_utc(T0)):
            try:
                with urllib.request.urlopen(base + "/") as r:
                    self.assertEqual(r.status, 200)
                with urllib.request.urlopen(base + "/jobs?view=pending") as r:
                    html = r.read().decode("utf-8")
                    self.assertIn("centene:1679594", html)
                with urllib.request.urlopen(base + "/job?key=centene:1679594") as r:
                    html = r.read().decode("utf-8")
                    self.assertIn("Reasons:", html)
                # confirm pending record through POST
                data = urllib.parse.urlencode({"key": "centene:1679594", "action": "confirm",
                                               "reason": "manual check ok", "evidence": "note"}).encode()
                req = urllib.request.Request(base + "/action", data=data, method="POST")
                with urllib.request.urlopen(req) as r:
                    body = r.read().decode("utf-8")
                    self.assertIn("confirmed", body)
                store = store_mod.load_store(self.store_path)
                self.assertEqual(store["records"]["centene:1679594"]["status"], "verified")
                self.assertTrue(os.path.exists(self.reviews_path))
                line = open(self.reviews_path, encoding="utf-8").read().strip().splitlines()[-1]
                entry = json.loads(line)
                self.assertEqual(entry["action"], "confirm")
                self.assertEqual(entry["before_status"], "pending")
                self.assertEqual(entry["after_status"], "verified")
                self.assertEqual(entry["reason"], "manual check ok")
                self.assertTrue(entry["at"])
                # confirm closed job is refused (hard rule) via HTTP
                data2 = urllib.parse.urlencode({"key": "centene:1679594", "action": "close",
                                                "reason": "filled", "evidence": "official"}).encode()
                with urllib.request.urlopen(urllib.request.Request(base + "/action", data=data2, method="POST")):
                    pass
                data3 = urllib.parse.urlencode({"key": "centene:1679594", "action": "confirm",
                                                "reason": "try bypass", "evidence": ""}).encode()
                with urllib.request.urlopen(urllib.request.Request(base + "/action", data=data3, method="POST")) as r:
                    body = r.read().decode("utf-8")
                self.assertIn("hard_rule_closed_or_rejected", body)
                store = store_mod.load_store(self.store_path)
                self.assertEqual(store["records"]["centene:1679594"]["status"], "closed")
                # exports
                with urllib.request.urlopen(base + "/export?format=json") as r:
                    exp = json.loads(r.read().decode("utf-8"))
                self.assertGreaterEqual(len(exp["records"]), 2)
                with urllib.request.urlopen(base + "/export?format=csv") as r:
                    csv_text = r.read().decode("utf-8")
                self.assertIn("effective_status", csv_text.splitlines()[0])
                # non-localhost Host refused
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request("GET", "/", headers={"Host": "evil.example"})
                self.assertEqual(conn.getresponse().status, 403)
                conn.close()
            finally:
                srv.shutdown()
                srv.server_close()
                t.join(timeout=3)

    def test_scheduler_examples_from_config(self):
        from tools.jobs import schedule
        s = schedule.build_schedule()
        self.assertIn("--mode discover", s["cron"])
        self.assertIn("--mode reverify", s["cron"])
        self.assertIn("PT12H", s["windows_task_xml"])
        self.assertIn("not registered", s["readme"].lower())
        self.assertEqual(s["frequencies"]["frontend_refresh_minutes"], 5)


class FrontendHarness(unittest.TestCase):
    def test_js_harness_all_pass(self):
        node = subprocess.run(["node", os.path.join(config.ROOT, "tools", "jobs", "tests", "js_harness.js")],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(node.returncode, 0, msg=node.stdout + node.stderr)
        data = json.loads(node.stdout)
        self.assertTrue(data["all_passed"], msg=node.stdout)
        self.assertGreaterEqual(data["total"], 10)


import urllib.parse  # noqa: E402

if __name__ == "__main__":
    unittest.main()
