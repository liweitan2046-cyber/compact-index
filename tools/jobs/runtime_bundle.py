# -*- coding: utf-8 -*-
"""M5.2 Linux VPS migration runtime bundle tool (Python standard library only).

Packages ONLY the private runtime state directories:
  * data/jobs/store/
  * data/jobs/schedule/
  * research/rn-supply/evidence/

Usage:
  python -B -X utf8 -m tools.jobs.runtime_bundle export --out <path.tar.gz>
  python -B -X utf8 -m tools.jobs.runtime_bundle verify --src <path.tar.gz>
  python -B -X utf8 -m tools.jobs.runtime_bundle import --src <path.tar.gz> \
      --target-root <dir> [--force]

Safety:
  * locks/, logs/, snapshots/, .env*, .wrangler/ and credential-looking files
    are always excluded on export and rejected on verify/import.
  * verify never extracts into the workspace; it reads archive members in memory.
  * import runs full verify first, refuses to overwrite existing files unless
    --force is passed, then writes each file via a same-directory temp file +
    os.replace (atomic per file).
"""
import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
INCLUDE_DIRS = (
    "data/jobs/store",
    "data/jobs/schedule",
    "research/rn-supply/evidence",
)
MANIFEST_NAME = "manifest.json"
SCHEMA = "compactindex.runtime_bundle.v1"
FORBIDDEN_DIR_PARTS = {"locks", "logs", "snapshots", ".wrangler", ".git"}
FORBIDDEN_NAME_RE = re.compile(
    r"(?:^\.env(?:$|[._-])|"
    r"(?:^|[._-])(?:token|tokens|secret|secrets|credential|credentials|apikey|api_key|password|passwd)(?:$|[._-])|"
    r"\.pem$|\.key$|(?:^|[._-])id_rsa(?:$|[._-])|(?:^|[._-])id_ed25519(?:$|[._-])|"
    r"^\.npmrc$|^\.netrc$|^\.wrangler$)",
    re.I,
)


class BundleError(Exception):
    pass


def _now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _git_head_sha(root):
    try:
        out = subprocess.check_output(
            ["git", "-C", root, "rev-parse", "HEAD"],
            stderr=subprocess.DEVNULL, timeout=10,
        )
        return out.decode("utf-8", "replace").strip()
    except Exception:  # noqa: BLE001 - non-git dirs are allowed (tests / export from tarball)
        return ""


def _normalize_rel(name):
    """Validate an archive member name and return a safe posix relative path.

    Raises BundleError on absolute paths, drive letters, backslashes, empty
    segments or any '..' traversal component.
    """
    raw = str(name or "")
    if not raw or "\x00" in raw:
        raise BundleError("invalid_path:empty_or_nul")
    if "\\" in raw:
        raise BundleError("path_traversal:backslash:" + raw[:120])
    if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        raise BundleError("path_traversal:absolute:" + raw[:120])
    parts = raw.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise BundleError("path_traversal:dot_segment:" + raw[:120])
    return "/".join(parts)


def _is_forbidden_path(rel):
    parts = rel.split("/")
    for p in parts:
        if p.lower() in FORBIDDEN_DIR_PARTS:
            return True
        if p.lower().startswith(".env"):
            return True
        if FORBIDDEN_NAME_RE.search(p):
            return True
    return False


def _is_allowed_rel(rel):
    if rel == MANIFEST_NAME:
        return True
    for d in INCLUDE_DIRS:
        if rel.startswith(d + "/") and len(rel) > len(d) + 1:
            return True
    return False


def _validate_file_member(rel):
    if _is_forbidden_path(rel):
        raise BundleError("forbidden_path:" + rel)
    if not _is_allowed_rel(rel):
        raise BundleError("path_outside_runtime_dirs:" + rel)


def export_bundle(out_path, root=None, now=None):
    """Create a tar.gz containing the private runtime state and manifest.json."""
    root = os.path.abspath(root or ROOT)
    out_path = os.path.abspath(out_path)
    files = []
    for d in INCLUDE_DIRS:
        base = os.path.join(root, *d.split("/"))
        if not os.path.isdir(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
            dirnames.sort()
            # never descend into forbidden sub-directories
            dirnames[:] = [dn for dn in dirnames
                           if dn.lower() not in FORBIDDEN_DIR_PARTS and not dn.lower().startswith(".env")
                           and not FORBIDDEN_NAME_RE.search(dn)]
            for fn in sorted(filenames):
                full = os.path.join(dirpath, fn)
                if os.path.islink(full) or not os.path.isfile(full):
                    continue
                rel = os.path.relpath(full, root).replace(os.sep, "/")
                if _is_forbidden_path(rel):
                    continue
                if not _is_allowed_rel(rel):
                    continue
                with open(full, "rb") as fh:
                    data = fh.read()
                files.append({"path": rel, "bytes": len(data), "sha256": _sha256_bytes(data)})
    files.sort(key=lambda x: x["path"])
    manifest = {
        "schema": SCHEMA,
        "exported_at": now or _now_iso(),
        "repo_head_sha": _git_head_sha(root),
        "included_dirs": list(INCLUDE_DIRS),
        "excluded": ["locks/", "logs/", "snapshots/", ".env*", ".wrangler/", "credential-like files"],
        "file_count": len(files),
        "total_bytes": sum(f["bytes"] for f in files),
        "files": files,
    }
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=1, sort_keys=True).encode("utf-8")

    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".runtime_bundle_", suffix=".tar.gz.tmp",
                                    dir=os.path.dirname(out_path) or ".")
    os.close(fd)
    try:
        with tarfile.open(tmp_path, "w:gz", format=tarfile.PAX_FORMAT) as tar:
            def add_bytes(arcname, data):
                ti = tarfile.TarInfo(arcname)
                ti.size = len(data)
                ti.mtime = 0
                ti.mode = 0o644
                ti.uid = 0
                ti.gid = 0
                ti.uname = ""
                ti.gname = ""
                tar.addfile(ti, io.BytesIO(data))

            add_bytes(MANIFEST_NAME, manifest_bytes)
            for entry in files:
                full = os.path.join(root, *entry["path"].split("/"))
                with open(full, "rb") as fh:
                    data = fh.read()
                add_bytes(entry["path"], data)
        os.replace(tmp_path, out_path)
    except Exception:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise
    return {
        "ok": True,
        "out": out_path,
        "file_count": manifest["file_count"],
        "total_bytes": manifest["total_bytes"],
        "repo_head_sha": manifest["repo_head_sha"],
        "files": files,
    }


def verify_bundle(src):
    """Verify archive structure, path safety, exclusions and SHA-256 manifest."""
    src = os.path.abspath(src)
    errors = []
    manifest = None
    contents = {}
    if not os.path.isfile(src):
        return {"ok": False, "errors": ["archive_not_found"], "file_count": 0, "total_bytes": 0,
                "manifest": None, "files": []}
    try:
        with tarfile.open(src, "r:gz") as tar:
            members = tar.getmembers()
            for m in members:
                if not m.isfile():
                    errors.append("non_regular_member:" + str(m.name)[:120])
                    continue
                try:
                    rel = _normalize_rel(m.name)
                except BundleError as e:
                    errors.append(str(e))
                    continue
                if rel in contents:
                    errors.append("duplicate_member:" + rel)
                    continue
                if rel != MANIFEST_NAME:
                    try:
                        _validate_file_member(rel)
                    except BundleError as e:
                        errors.append(str(e))
                        continue
                extracted = tar.extractfile(m)
                data = extracted.read() if extracted is not None else b""
                contents[rel] = data
    except (tarfile.TarError, OSError, EOFError) as e:
        return {"ok": False, "errors": errors + ["invalid_archive:" + type(e).__name__],
                "file_count": 0, "total_bytes": 0, "manifest": None, "files": []}

    if MANIFEST_NAME not in contents:
        errors.append("manifest_missing")
    else:
        try:
            manifest = json.loads(contents[MANIFEST_NAME].decode("utf-8"))
            if not isinstance(manifest, dict):
                raise ValueError("manifest_not_object")
        except Exception as e:  # noqa: BLE001
            errors.append("manifest_invalid:" + type(e).__name__)
            manifest = None

    manifest_files = []
    if manifest is not None:
        if manifest.get("schema") != SCHEMA:
            errors.append("manifest_schema_mismatch")
        raw_files = manifest.get("files")
        if not isinstance(raw_files, list):
            errors.append("manifest_files_invalid")
            raw_files = []
        seen = set()
        for item in raw_files:
            if not isinstance(item, dict):
                errors.append("manifest_entry_invalid")
                continue
            p = item.get("path")
            try:
                rel = _normalize_rel(p)
            except BundleError as e:
                errors.append(str(e))
                continue
            if rel == MANIFEST_NAME:
                errors.append("manifest_lists_itself")
                continue
            try:
                _validate_file_member(rel)
            except BundleError as e:
                errors.append(str(e))
                continue
            if rel in seen:
                errors.append("manifest_duplicate_path:" + rel)
                continue
            seen.add(rel)
            manifest_files.append({"path": rel, "bytes": item.get("bytes"), "sha256": str(item.get("sha256") or "")})
        listed = {f["path"] for f in manifest_files}
        archived = {p for p in contents if p != MANIFEST_NAME}
        for p in sorted(archived - listed):
            errors.append("unlisted_file:" + p)
        for p in sorted(listed - archived):
            errors.append("missing_file:" + p)
        for f in manifest_files:
            if f["path"] not in contents:
                continue
            data = contents[f["path"]]
            if isinstance(f.get("bytes"), int) and f["bytes"] != len(data):
                errors.append("size_mismatch:" + f["path"])
            if f["sha256"].lower() != _sha256_bytes(data):
                errors.append("sha256_mismatch:" + f["path"])
        if isinstance(manifest.get("file_count"), int) and manifest["file_count"] != len(manifest_files):
            errors.append("manifest_file_count_mismatch")
        if isinstance(manifest.get("total_bytes"), int) and manifest["total_bytes"] != sum(
                f["bytes"] for f in manifest_files if isinstance(f.get("bytes"), int)):
            errors.append("manifest_total_bytes_mismatch")

    return {
        "ok": not errors,
        "errors": errors,
        "file_count": len(manifest_files),
        "total_bytes": sum(f["bytes"] for f in manifest_files if isinstance(f.get("bytes"), int)),
        "repo_head_sha": (manifest or {}).get("repo_head_sha", ""),
        "exported_at": (manifest or {}).get("exported_at", ""),
        "manifest": manifest,
        "files": manifest_files,
    }


def import_bundle(src, target_root, force=False):
    """Verify then atomically write bundle files under target_root."""
    res = verify_bundle(src)
    if not res.get("ok"):
        return {"ok": False, "errors": res.get("errors") or ["verify_failed"],
                "imported": 0, "total_bytes": 0, "target_root": os.path.abspath(target_root)}
    target_root = os.path.abspath(target_root)
    files = res.get("manifest", {}).get("files") or []
    os.makedirs(target_root, exist_ok=True)
    target_real = os.path.realpath(target_root)

    # Pre-flight: path safety and overwrite protection before writing anything.
    conflicts = []
    dests = []
    for f in files:
        rel = _normalize_rel(f["path"])
        dest = os.path.abspath(os.path.join(target_root, *rel.split("/")))
        if os.path.commonpath([os.path.realpath(dest), target_real]) != target_real:
            return {"ok": False, "errors": ["target_path_escape:" + rel], "imported": 0,
                    "total_bytes": 0, "target_root": target_root}
        if os.path.exists(dest) and not force:
            conflicts.append(rel)
        dests.append((rel, dest))
    if conflicts:
        return {"ok": False, "errors": ["target_exists:" + p for p in sorted(conflicts)],
                "imported": 0, "total_bytes": 0, "target_root": target_root,
                "hint": "pass --force to overwrite existing runtime files"}

    staging = tempfile.mkdtemp(prefix=".runtime_import_", dir=target_root)
    try:
        # Stage + re-verify every file from the archive before touching targets.
        staged = []
        with tarfile.open(os.path.abspath(src), "r:gz") as tar:
            members = {_normalize_rel(m.name): m for m in tar.getmembers() if m.isfile()}
            for f in files:
                rel = f["path"]
                m = members.get(rel)
                if m is None:
                    raise BundleError("missing_member:" + rel)
                data = tar.extractfile(m).read()
                if _sha256_bytes(data) != str(f["sha256"]).lower():
                    raise BundleError("sha256_mismatch:" + rel)
                sp = os.path.join(staging, *rel.split("/"))
                os.makedirs(os.path.dirname(sp), exist_ok=True)
                with open(sp, "wb") as fh:
                    fh.write(data)
                staged.append((rel, sp, len(data)))
        imported_bytes = 0
        for rel, sp, size in staged:
            dest = os.path.abspath(os.path.join(target_root, *rel.split("/")))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".rb_", dir=os.path.dirname(dest))
            try:
                with os.fdopen(fd, "wb") as fh:
                    with open(sp, "rb") as src_fh:
                        fh.write(src_fh.read())
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp, dest)
            except Exception:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                raise
            imported_bytes += size
        return {
            "ok": True,
            "errors": [],
            "imported": len(staged),
            "total_bytes": imported_bytes,
            "target_root": target_root,
            "files": [rel for rel, _sp, _sz in staged],
        }
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "errors": [type(e).__name__ + ":" + str(e)[:200]],
                "imported": 0, "total_bytes": 0, "target_root": target_root}
    finally:
        try:
            import shutil
            shutil.rmtree(staging, ignore_errors=True)
        except Exception:  # noqa: BLE001
            pass


def _summary(res):
    return {
        "ok": bool(res.get("ok")),
        "errors": res.get("errors") or [],
        "file_count": res.get("file_count"),
        "total_bytes": res.get("total_bytes"),
        "imported": res.get("imported"),
        "repo_head_sha": res.get("repo_head_sha"),
        "exported_at": res.get("exported_at"),
        "out": res.get("out"),
        "target_root": res.get("target_root"),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="CompactIndex runtime state bundle (export/verify/import)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pe = sub.add_parser("export", help="package private runtime state into a tar.gz with manifest")
    pe.add_argument("--out", required=True)
    pe.add_argument("--root", default="", help=argparse.SUPPRESS)
    pv = sub.add_parser("verify", help="verify archive safety and SHA-256 manifest without extracting")
    pv.add_argument("--src", required=True)
    pi = sub.add_parser("import", help="verify then atomically import into a target root directory")
    pi.add_argument("--src", required=True)
    pi.add_argument("--target-root", required=True)
    pi.add_argument("--force", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "export":
        try:
            res = export_bundle(args.out, root=args.root or None)
        except Exception as e:  # noqa: BLE001
            print(json.dumps({"ok": False, "errors": [type(e).__name__ + ":" + str(e)[:200]]}, ensure_ascii=False))
            return 1
    elif args.cmd == "verify":
        res = verify_bundle(args.src)
    else:
        res = import_bundle(args.src, args.target_root, force=args.force)
    print(json.dumps(_summary(res), ensure_ascii=False, sort_keys=True))
    if res.get("ok"):
        return 0
    if res.get("hint"):
        print(res["hint"], file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
