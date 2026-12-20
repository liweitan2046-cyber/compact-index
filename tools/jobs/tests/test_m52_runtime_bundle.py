# -*- coding: utf-8 -*-
"""Offline unit tests for tools.jobs.runtime_bundle (M5.2 VPS migration bundle)."""
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest

from tools.jobs import runtime_bundle as rb


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mode = "wb" if isinstance(data, (bytes, bytearray)) else "w"
    with open(path, mode) as fh:
        fh.write(data if mode == "wb" else data)


def _make_source_root(base):
    root = os.path.join(base, "src")
    _write(os.path.join(root, "data", "jobs", "store", "jobs.json"), b'{"records": {"a:b": {"x": 1}}}\n')
    _write(os.path.join(root, "data", "jobs", "schedule", "schedule.json"), b'{"daily": "01:30Z"}\n')
    _write(os.path.join(root, "data", "jobs", "schedule", "daily_sync_state_production.json"), b'{"last_valid_supply_at": "2026-12-20T01:30:00Z"}\n')
    _write(os.path.join(root, "research", "rn-supply", "evidence", "m51", "run1", "official", "a__1.html"), b"<html>evidence \x00\xff bytes</html>")
    # forbidden material that must never be packed
    _write(os.path.join(root, ".env"), b"CLOUDFLARE_API_TOKEN=secret\n")
    _write(os.path.join(root, ".env.production"), b"CLOUDFLARE_API_TOKEN=secret\n")
    _write(os.path.join(root, "data", "jobs", "store", ".env.local"), b"TOKEN=secret\n")
    _write(os.path.join(root, "data", "jobs", "locks", "run.lock"), b'{"pid": 1}')
    _write(os.path.join(root, "data", "jobs", "logs", "daily-sync-x.json"), b"{}")
    _write(os.path.join(root, "data", "jobs", "snapshots", "20260101", "store.json"), b"{}")
    _write(os.path.join(root, "data", "jobs", "schedule", "api_token.txt"), b"secret")
    _write(os.path.join(root, ".wrangler", "state.json"), b"{}")
    _write(os.path.join(root, "research", "rn-supply", "evidence", "credentials.json"), b"{}")
    return root


def _add(tar, name, data):
    ti = tarfile.TarInfo(name)
    ti.size = len(data)
    ti.mtime = 0
    tar.addfile(ti, io.BytesIO(data))


def _build_archive(path, entries, manifest=None, extra_manifest=None):
    """entries: {name: bytes}; manifest defaults to a correct manifest for entries."""
    files = []
    if manifest is None:
        for name, data in entries.items():
            if name == rb.MANIFEST_NAME:
                continue
            files.append({"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
        manifest = {
            "schema": rb.SCHEMA,
            "exported_at": "2026-12-20T00:00:00Z",
            "repo_head_sha": "deadbeef",
            "file_count": len(files),
            "total_bytes": sum(f["bytes"] for f in files),
            "files": files,
        }
    if extra_manifest:
        manifest = dict(manifest)
        manifest.update(extra_manifest)
    mbytes = json.dumps(manifest).encode("utf-8")
    with tarfile.open(path, "w:gz") as tar:
        _add(tar, rb.MANIFEST_NAME, mbytes)
        for name, data in entries.items():
            if name == rb.MANIFEST_NAME:
                continue
            _add(tar, name, data)


class TestRuntimeBundle(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_export_verify_import_roundtrip_bytes(self):
        root = _make_source_root(self.base)
        out = os.path.join(self.base, "bundle.tar.gz")
        exp = rb.export_bundle(out, root=root, now="2026-12-20T10:00:00Z")
        self.assertTrue(exp["ok"])
        self.assertEqual(exp["file_count"], 4)
        self.assertEqual(exp["repo_head_sha"], rb._git_head_sha(root))
        self.assertTrue(os.path.isfile(out))

        ver = rb.verify_bundle(out)
        self.assertTrue(ver["ok"], ver["errors"])
        self.assertEqual(ver["file_count"], 4)
        self.assertEqual(ver["exported_at"], "2026-12-20T10:00:00Z")
        paths = sorted(f["path"] for f in ver["files"])
        self.assertEqual(paths, [
            "data/jobs/schedule/daily_sync_state_production.json",
            "data/jobs/schedule/schedule.json",
            "data/jobs/store/jobs.json",
            "research/rn-supply/evidence/m51/run1/official/a__1.html",
        ])

        target = os.path.join(self.base, "target")
        imp = rb.import_bundle(out, target)
        self.assertTrue(imp["ok"], imp["errors"])
        self.assertEqual(imp["imported"], 4)
        for rel in paths:
            with open(os.path.join(root, *rel.split("/")), "rb") as fh:
                src_bytes = fh.read()
            with open(os.path.join(target, *rel.split("/")), "rb") as fh:
                dst_bytes = fh.read()
            self.assertEqual(src_bytes, dst_bytes, rel)

    def test_export_excludes_env_locks_logs_snapshots_wrangler_and_secrets(self):
        root = _make_source_root(self.base)
        out = os.path.join(self.base, "bundle.tar.gz")
        exp = rb.export_bundle(out, root=root)
        self.assertTrue(exp["ok"])
        names = [f["path"] for f in exp["files"]]
        joined = "\n".join(names).lower()
        for bad in (".env", "lock", "/logs/", "snapshots", ".wrangler", "token", "credential", "api_token"):
            self.assertNotIn(bad, joined, bad)
        self.assertEqual(len(names), 4)
        with tarfile.open(out, "r:gz") as tar:
            members = [m.name for m in tar.getmembers()]
        self.assertEqual(sorted(members), sorted([rb.MANIFEST_NAME] + names))
        with tarfile.open(out, "r:gz") as tar:
            manifest = json.loads(tar.extractfile(rb.MANIFEST_NAME).read().decode("utf-8"))
        self.assertEqual(manifest["schema"], rb.SCHEMA)
        self.assertTrue(manifest["exported_at"].endswith("Z"))
        self.assertIn("repo_head_sha", manifest)
        for item in manifest["files"]:
            self.assertEqual(set(item.keys()), {"path", "bytes", "sha256"})
            self.assertEqual(len(item["sha256"]), 64)

    def test_verify_rejects_path_traversal_and_absolute_paths(self):
        good = "data/jobs/store/jobs.json"
        for bad_name, expect in (("../evil.txt", "path_traversal"), ("/etc/passwd", "path_traversal"),
                                 ("data/jobs/store/../../evil.txt", "path_traversal"),
                                 ("C:/Windows/evil.txt", "path_traversal"),
                                 ("data\\jobs\\store\\jobs.json", "path_traversal")):
            out = os.path.join(self.base, "bad_%s.tar.gz" % abs(hash(bad_name)))
            _build_archive(out, {good: b"{}", bad_name: b"evil"})
            ver = rb.verify_bundle(out)
            self.assertFalse(ver["ok"], bad_name)
            self.assertTrue(any(expect in e for e in ver["errors"]), (bad_name, ver["errors"]))
            target = os.path.join(self.base, "t_%s" % abs(hash(bad_name)))
            imp = rb.import_bundle(out, target)
            self.assertFalse(imp["ok"])
            self.assertFalse(os.path.exists(os.path.join(self.base, "evil.txt")))
            self.assertFalse(os.path.exists(target) and os.listdir(target))

    def test_verify_rejects_tampered_sha256_and_size(self):
        data = b'{"records": {}}'
        entries = {"data/jobs/store/jobs.json": data}
        out = os.path.join(self.base, "tampered.tar.gz")
        manifest = {
            "schema": rb.SCHEMA, "exported_at": "2026-12-20T00:00:00Z", "repo_head_sha": "x",
            "file_count": 1, "total_bytes": len(data),
            "files": [{"path": "data/jobs/store/jobs.json", "bytes": len(data),
                       "sha256": "0" * 64}],
        }
        _build_archive(out, entries, manifest=manifest)
        ver = rb.verify_bundle(out)
        self.assertFalse(ver["ok"])
        self.assertTrue(any(e.startswith("sha256_mismatch:") for e in ver["errors"]), ver["errors"])
        self.assertFalse(rb.import_bundle(out, os.path.join(self.base, "target"))["ok"])

        # tamper archive content after a valid export
        root = _make_source_root(self.base)
        good = os.path.join(self.base, "good.tar.gz")
        rb.export_bundle(good, root=root)
        with tarfile.open(good, "r:gz") as tar:
            items = [(m.name, tar.extractfile(m).read()) for m in tar.getmembers()]
        bad = os.path.join(self.base, "content_changed.tar.gz")
        with tarfile.open(bad, "w:gz") as tar:
            for name, payload in items:
                if name == "data/jobs/store/jobs.json":
                    payload = payload + b" "
                _add(tar, name, payload)
        ver2 = rb.verify_bundle(bad)
        self.assertFalse(ver2["ok"])
        self.assertTrue(any("size_mismatch" in e or "sha256_mismatch" in e for e in ver2["errors"]))

    def test_verify_rejects_forbidden_paths_even_if_manifest_lists_them(self):
        for bad in ("data/jobs/logs/secret.log", "data/jobs/locks/run.lock",
                    "data/jobs/snapshots/x/store.json", "data/jobs/store/.env",
                    ".wrangler/state.json", "data/jobs/schedule/credentials.json",
                    "data/jobs/store/token.txt", "other/outside.txt"):
            out = os.path.join(self.base, "forbid_%s.tar.gz" % abs(hash(bad)))
            entries = {"data/jobs/store/jobs.json": b"{}", bad: b"secret"}
            _build_archive(out, entries)
            ver = rb.verify_bundle(out)
            self.assertFalse(ver["ok"], bad)
            self.assertTrue(any(("forbidden_path" in e or "path_outside" in e) for e in ver["errors"]),
                            (bad, ver["errors"]))

    def test_verify_rejects_missing_manifest_and_unlisted_file(self):
        out = os.path.join(self.base, "no_manifest.tar.gz")
        with tarfile.open(out, "w:gz") as tar:
            _add(tar, "data/jobs/store/jobs.json", b"{}")
        ver = rb.verify_bundle(out)
        self.assertFalse(ver["ok"])
        self.assertIn("manifest_missing", ver["errors"])

        bad = os.path.join(self.base, "unlisted.tar.gz")
        _build_archive(bad, {"data/jobs/store/jobs.json": b"{}"},
                       extra_manifest={"files": [
                           {"path": "data/jobs/store/jobs.json", "bytes": 2,
                            "sha256": hashlib.sha256(b"{}").hexdigest()}]})
        with tarfile.open(bad, "r:gz") as tar:
            items = [(m.name, tar.extractfile(m).read()) for m in tar.getmembers()]
        with tarfile.open(bad, "w:gz") as tar:
            for name, payload in items:
                _add(tar, name, payload)
            _add(tar, "data/jobs/schedule/extra.json", b"{}")
        ver2 = rb.verify_bundle(bad)
        self.assertFalse(ver2["ok"])
        self.assertTrue(any(e.startswith("unlisted_file:") for e in ver2["errors"]), ver2["errors"])

    def test_import_refuses_overwrite_without_force(self):
        root = _make_source_root(self.base)
        out = os.path.join(self.base, "bundle.tar.gz")
        rb.export_bundle(out, root=root)
        target = os.path.join(self.base, "target")
        os.makedirs(os.path.join(target, "data", "jobs", "store"), exist_ok=True)
        existing = os.path.join(target, "data", "jobs", "store", "jobs.json")
        _write(existing, b'{"records": {"existing": true}}')
        before = open(existing, "rb").read()
        imp = rb.import_bundle(out, target, force=False)
        self.assertFalse(imp["ok"])
        self.assertTrue(any(e.startswith("target_exists:") for e in imp["errors"]), imp["errors"])
        self.assertEqual(open(existing, "rb").read(), before)
        self.assertFalse(os.path.exists(os.path.join(target, "data", "jobs", "schedule", "schedule.json")))

        imp2 = rb.import_bundle(out, target, force=True)
        self.assertTrue(imp2["ok"], imp2["errors"])
        self.assertEqual(imp2["imported"], 4)
        with open(os.path.join(root, "data", "jobs", "store", "jobs.json"), "rb") as fh:
            self.assertEqual(open(existing, "rb").read(), fh.read())

    def test_cli_export_verify_import(self):
        root = _make_source_root(self.base)
        out = os.path.join(self.base, "cli.tar.gz")
        target = os.path.join(self.base, "cli_target")
        env = dict(os.environ)
        env["PYTHONPATH"] = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
        p1 = subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", "tools.jobs.runtime_bundle",
                             "export", "--out", out, "--root", root],
                            capture_output=True, text=True, env=env)
        self.assertEqual(p1.returncode, 0, p1.stderr + p1.stdout)
        self.assertTrue(json.loads(p1.stdout.strip().splitlines()[-1])["ok"])
        p2 = subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", "tools.jobs.runtime_bundle",
                             "verify", "--src", out], capture_output=True, text=True, env=env)
        self.assertEqual(p2.returncode, 0, p2.stderr + p2.stdout)
        self.assertTrue(json.loads(p2.stdout.strip().splitlines()[-1])["ok"])
        p3 = subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", "tools.jobs.runtime_bundle",
                             "import", "--src", out, "--target-root", target],
                            capture_output=True, text=True, env=env)
        self.assertEqual(p3.returncode, 0, p3.stderr + p3.stdout)
        self.assertTrue(json.loads(p3.stdout.strip().splitlines()[-1])["ok"])
        # second import without --force must fail
        p4 = subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", "tools.jobs.runtime_bundle",
                             "import", "--src", out, "--target-root", target],
                            capture_output=True, text=True, env=env)
        self.assertNotEqual(p4.returncode, 0)


if __name__ == "__main__":
    unittest.main()
