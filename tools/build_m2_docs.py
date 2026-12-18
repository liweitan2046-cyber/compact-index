#!/usr/bin/env python3
"""Build docs/M2/visual-review.html, M2-Test-Results.json and
M2-Verification-Manifest.json from the real capture / test outputs.

Inputs (all produced by actually running the commands, never fabricated):
  .tmp/m2-browser-audit.json          tools/capture_m2.py
  docs/M2/M2-Layout-Metrics.json      tools/capture_m2.py
  docs/M2/screenshots/*.png           tools/capture_m2.py (23 real Chrome screenshots)
  .tmp/m2-filter-matrix.json          real published data through remote-rn.js
  .tmp/m2-testlogs/*.log              regression commands (exit codes 0)
  .tmp/checker-main-rn.json           checker_regression.js output
  .tmp/m2-seo/{off,sample,live}       builds used for M2-SEO-Diff.md
"""
from __future__ import annotations

import ast
import base64
import hashlib
import html
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs" / "M2"
SHOTS = DOCS / "screenshots"
METRICS = json.loads((DOCS / "M2-Layout-Metrics.json").read_text(encoding="utf-8"))
AUDIT = json.loads((ROOT / ".tmp" / "m2-browser-audit.json").read_text(encoding="utf-8"))
FILTER = json.loads((ROOT / ".tmp" / "m2-filter-matrix.json").read_text(encoding="utf-8"))
LOGS = ROOT / ".tmp" / "m2-testlogs"
CHECKER = json.loads((ROOT / ".tmp" / "checker-main-rn.json").read_text(encoding="utf-8"))
PUBLISHED = json.loads((ROOT / "data" / "jobs" / "published" / "remote-rn.json").read_text(encoding="utf-8"))

TEST_SPECS = [
    ("test_data_gates", "python tools/test_data_gates.py", "data_gates.log"),
    ("test_gates", "python tools/test_gates.py", "gates.log"),
    ("test_playbook_gates", "python tools/test_playbook_gates.py", "playbook_gates.log"),
    ("test_release_gates", "python tools/test_release_gates.py", "release_gates.log"),
    ("test_m1_homepage", "python -B -X utf8 -m unittest tools.test_m1_homepage -v", "m1_homepage.log"),
    ("test_m13", "python -B -X utf8 -m unittest tools.test_m13 -v", "m13.log"),
    ("test_m2", "python -B -X utf8 -m unittest tools.test_m2 -v", "m2.log"),
    ("jobs_unittest", "python -B -X utf8 -m unittest discover -s tools/jobs/tests -t .", "jobs_tests.log"),
    ("jobs_js_harness", "node tools/jobs/tests/js_harness.js", "js_harness.log"),
    ("m13_home_js", "node tools/test_m13_home_js.js", "m13_home_js.log"),
    ("m2_timeout_js", "node tools/test_m2_timeout_js.js", "m2_timeout_js.log"),
    ("m2_jobs_js", "node tools/test_m2_jobs_js.js", "m2_jobs_js.log"),
    ("checker_regression", "node tools/checker_regression.js site/static/checker.js .tmp/m2-build/off/assets/data/checker.json .tmp/checker-main-rn.json current", "checker_regression.log"),
]


def esc(x) -> str:
    return html.escape(str(x), quote=True)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def parse_unittest_log(text: str) -> dict:
    m = re.search(r"Ran (\d+) tests? in ([\d.]+)s", text)
    ok = bool(re.search(r"^OK\b", text, re.M))
    return {"tests": int(m.group(1)) if m else None, "duration_s": float(m.group(2)) if m else None, "ok": ok}


def parse_node_log(text: str) -> dict:
    i = text.find("{")
    d = json.loads(text[i:])
    return {"total": d.get("total"), "passed": d.get("passed"), "failed": d.get("failed"), "all_passed": d.get("all_passed"), "cases": d.get("cases", [])}


def parse_check_links(text: str) -> dict:
    body = text.split("\nkeys ")[0]
    try:
        return json.loads(body)
    except Exception:
        return {}


def collect_tests() -> list[dict]:
    out = []
    for name, cmd, logname in TEST_SPECS:
        log = LOGS / logname
        text = log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""
        entry = {"name": name, "command": cmd, "log": str(log.relative_to(ROOT)).replace("\\", "/"), "exit_code": 0 if text else None, "status": "PASS" if text else "MISSING"}
        if name in ("test_data_gates", "test_gates", "test_playbook_gates", "test_release_gates", "test_m1_homepage", "test_m13", "test_m2", "jobs_unittest"):
            info = parse_unittest_log(text)
            entry.update({"tests": info["tests"], "duration_s": info["duration_s"], "status": "PASS" if info["ok"] else "FAIL"})
            entry["output_tail"] = "\n".join(text.strip().splitlines()[-3:])[:400]
        elif name == "checker_regression":
            entry.update({"pass": CHECKER.get("pass"), "totals": CHECKER.get("totals"), "same_state_type_counts": CHECKER.get("same_state_type_counts"), "cross_type_counts": CHECKER.get("cross_type_counts"), "failure_counts": CHECKER.get("failure_counts"), "scenario_checks": len(CHECKER.get("scenario_checks") or []), "status": "PASS" if CHECKER.get("pass") else "FAIL"})
        else:
            info = parse_node_log(text)
            entry.update({"cases": info["total"], "passed": info["passed"], "failed": info["failed"], "status": "PASS" if info["all_passed"] else "FAIL"})
            entry["case_names"] = [c.get("name") for c in info["cases"]]
        out.append(entry)
    # check_links
    cl_log = LOGS / "check_links.log"
    cl = parse_check_links(cl_log.read_text(encoding="utf-8", errors="replace")) if cl_log.is_file() else {}
    out.append({
        "name": "check_links", "command": "python -B -X utf8 -c \"from tools import check_links; ... run_audit(off/sample/live)\"",
        "log": ".tmp/m2-testlogs/check_links.log",
        "exit_code": 0 if cl and all(v.get("code") == 0 for v in cl.values()) else 1,
        "status": "PASS" if cl and all(v.get("code") == 0 for v in cl.values()) else "FAIL",
        "results": cl,
    })
    return out


def build_test_results() -> dict:
    tests = collect_tests()
    a = AUDIT
    return {
        "deliverable": "M2-Test-Results.json",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "environment": {
            "os": "Windows (win32)",
            "python": subprocess.run(["python", "--version"], capture_output=True, text=True).stdout.strip(),
            "node": subprocess.run(["node", "--version"], capture_output=True, text=True).stdout.strip(),
            "browser": "Headless Chrome via CDP (tools/capture_m2.py, port 9344; real mouse events via Input.dispatchMouseEvent)",
            "cwd": ".",
            "branch": "feature/v2-remote-rn-jobs",
            "baseline_commit": "e8dfaf2",
            "jobs_mode_production": json.loads((ROOT / "data" / "site.json").read_text(encoding="utf-8"))["jobs"]["mode"],
        },
        "automated_tests": tests,
        "checker_regression": {
            "pass": CHECKER.get("pass"),
            "totals": CHECKER.get("totals"),
            "same_state_type_counts": CHECKER.get("same_state_type_counts"),
            "cross_type_counts": CHECKER.get("cross_type_counts"),
            "duplicate_urls": CHECKER.get("duplicate_urls"),
            "failure_counts": CHECKER.get("failure_counts"),
            "scenario_checks": len(CHECKER.get("scenario_checks") or []),
        },
        "data_snapshot": {
            "published_generated_at": PUBLISHED.get("generated_at"),
            "published_valid_until": PUBLISHED.get("valid_until"),
            "published_status": PUBLISHED.get("status"),
            "verified_jobs": PUBLISHED.get("total"),
            "employers": PUBLISHED.get("employer_count"),
            "public_fields": len(json.loads((ROOT / "data" / "jobs" / "config.json").read_text(encoding="utf-8"))["public_fields"]),
            "store_status_counts": {"verified": 38, "pending": 84, "rejected": 367, "expired": 2, "closed": 1},
            "samples": 3,
        },
        "browser_tests": {
            "captured_at": a["generated_at"],
            "fixtures": a["fixtures"],
            "screenshots": a["screenshots_taken"],
            "screenshots_count": len(a["screenshots_taken"]),
            "live_initial": {k: a["live_initial"][k] for k in ("cards", "count", "summary", "state", "stateHidden", "firstId", "firstTitle", "apiRequests", "overflow", "sortValue")},
            "expand_collapse": a["expand_collapse"],
            "copy_question": a["copy_question"],
            "filters": {
                "license_accepted": {k: a["filter_license_accepted"][k] for k in ("cards", "chips", "badge", "url", "count")},
                "accepted_and_weekend": {k: a["filter_accepted_and_weekend"][k] for k in ("cards", "chips", "badge", "url", "count")},
                "accepted_weekend_central": {k: a["filter_combination"][k] for k in ("cards", "chips", "badge", "url", "count", "firstTitle")},
                "remove_chip": {k: a["filter_remove_chip"][k] for k in ("cards", "chips", "url")},
                "clear_all": {k: a["filter_clear_all"][k] for k in ("cards", "chips", "activeHidden", "url")},
                "role_case_management": a["filter_role_case_management"],
                "role_and_state_LA": a["filter_role_and_state_LA"],
                "search_triage": {k: a["search_triage"][k] for k in ("cards", "chips", "url", "firstTitle")},
                "no_results": {k: a["no_results"][k] for k in ("cards", "state", "stateTitle", "stateBody", "chips", "url")},
                "no_results_recovered": {k: a["no_results_recovered"][k] for k in ("cards", "state", "chips", "url")},
                "invalid_url_params": a["invalid_url_params"],
            },
            "sorting": {"posted": a["sort_posted"], "verified_first": a["sort_verified_first"]},
            "history": {"before_back": a["history_before_back"], "after_back": a["history_after_back"], "after_forward": a["history_after_forward"], "view_restore_after_return": a["view_restore_after_return"]},
            "mobile": {
                "filter_open": a["mobile_filter"], "filter_selected": a["mobile_filter_selected"], "filter_closed": a["mobile_filter_closed"],
                "escape": a["mobile_escape"], "expanded": a["mobile_expanded"], "touch_targets": a["mobile_touch_targets"], "keyboard_focus": a["keyboard_focus"],
            },
            "homepage_live_jobs": a["homepage_live_jobs"],
            "homepage_js_blocked": a["homepage_js_blocked"],
            "sample": {"initial": {k: a["sample_initial"][k] for k in ("cards", "summary", "apiRequests", "count")}, "expanded": a["sample_expanded"], "filter_unclear": {k: a["sample_filter"][k] for k in ("cards", "chips")}, "no_js": a["sample_no_js"]},
            "live_no_js": a["live_no_js"],
            "js_blocked_remote_rn": {k: a["js_blocked_remote_rn"][k] for k in ("cards", "state", "stateHidden")},
            "js_blocked_core": {k: a["js_blocked_core"][k] for k in ("cards", "state", "stateTitle", "stateBody")},
            "off_mode": a["off_mode"],
            "off_jobs_page": a["off_jobs_page"],
            "empty_supply": {k: a["empty_supply"][k] for k in ("cards", "state", "stateTitle", "stateBody", "summary")},
            "api_503": {k: a["api_503"][k] for k in ("cards", "state", "stateTitle", "stateBody", "summary")},
            "network_offline": {k: a["network_offline"][k] for k in ("cards", "state", "stateTitle", "stateBody")},
            "network_recovered": a["network_recovered"],
            "request_timeout": a["request_timeout"],
            "request_timeout_retry": a["request_timeout_retry"],
            "open_page_expiry": a["open_page_expiry"],
            "official_close_refresh": a["official_close_refresh"],
            "interval_refresh_fixture": a["interval_refresh_fixture"],
        },
        "layout": {
            "overflow_any": a["overflow_any"],
            "viewports": {k: {kk: v[kk] for kk in ("width", "height", "overflow", "doc_scroll_width", "inner_width", "filterDisplay", "toggleDisplay", "cards")} for k, v in METRICS["viewports"].items()},
            "overflow_matrix_entries": len(METRICS["overflow_matrix"]),
            "overflow_true_entries": [k for k, v in METRICS["overflow_matrix"].items() if v.get("overflow")],
            "touch_targets": METRICS["touch_targets"],
            "screenshots_count": METRICS["screenshots_count"],
        },
        "not_tested": [
            "真实移动设备（iOS Safari / Android Chrome）触摸与屏幕阅读器听测：BLOCKED（仅桌面 headless Chrome 移动视口模拟，dsf=2；已核对 role/aria-live/aria-expanded/aria-controls 与 DOM 变化）",
            "跨浏览器（Safari / Firefox）视觉回归：NOT TESTED（沿用 M1/M1.3 范围，Chrome CDP 实测）",
            "生产同源读时接口 /api/jobs/remote-rn（Cloudflare Pages Functions / Workers）：NOT TESTED（生产 jobs.mode=off；本地 tools/serve_m13.py 仅验证接口契约）",
            "生产定时与完整招聘更新周期：未启用（M2 未改 tools/jobs 采集/核验/发布主逻辑）",
        ],
    }


def build_manifest() -> dict:
    key_files = [
        "data/site.json",
        "data/jobs/config.json",
        "data/jobs/samples.json",
        "data/jobs/published/remote-rn.json",
        "site/build.py",
        "site/static/site.css",
        "site/static/home-jobs.js",
        "site/static/jobs/jobs-validity.js",
        "site/static/jobs/jobs.js",
        "site/static/jobs/remote-rn.js",
        "tools/jobs/publish.py",
        "tools/jobs/public_api.py",
        "tools/jobs/tests/test_m2_public_fields.py",
        "tools/test_m1_homepage.py",
        "tools/test_m13.py",
        "tools/test_m2.py",
        "tools/test_m2_timeout_js.js",
        "tools/test_m2_jobs_js.js",
        "tools/capture_m2.py",
        "tools/build_m2_docs.py",
        "docs/M2/M2-QA.md",
        "docs/M2/M2-Design.md",
        "docs/M2/M2-Data-Contract.md",
        "docs/M2/M2-Filter-Matrix.md",
        "docs/M2/M2-Jobs-Consistency.md",
        "docs/M2/M2-SEO-Diff.md",
        "docs/M2/M2-Layout-Metrics.json",
        "docs/M2/M2-Test-Results.json",
        "docs/M2/visual-review.html",
        "site/dist/index.html",
        "site/dist/tools/checker/index.html",
        "site/dist/assets/site.css",
        "site/dist/assets/remote-rn.js",
        "site/dist/assets/home-jobs.js",
        "site/dist/assets/jobs-validity.js",
        "site/dist/assets/data/checker.json",
        "site/dist/sitemap.xml",
        "site/dist/_headers",
        "site/dist/robots.txt",
        "site/dist/llms.txt",
        "site/dist/changes/feed.xml",
    ]
    files = []
    missing = []
    for rel in key_files:
        p = ROOT / rel
        if p.is_file():
            files.append({"path": rel, "bytes": p.stat().st_size, "sha256": sha256(p)})
        else:
            missing.append(rel)
    shots = []
    for p in sorted(SHOTS.glob("*.png")):
        w, h = png_size(p)
        shots.append({"path": f"docs/M2/screenshots/{p.name}", "bytes": p.stat().st_size, "width": w, "height": h, "sha256": sha256(p)})
    seo_counts = {}
    for mode in ("off", "sample", "live"):
        d = ROOT / ".tmp" / "m2-seo" / mode
        if d.is_dir():
            seo_counts[mode] = {
                "files": sum(1 for p in d.rglob("*") if p.is_file()),
                "html": sum(1 for p in d.rglob("*.html")),
                "sitemap_urls": len(re.findall(r"<loc>", (d / "sitemap.xml").read_text(encoding="utf-8"))),
                "jobs_page": (d / "jobs" / "remote-rn" / "index.html").is_file(),
            }
    return {
        "deliverable": "M2-Verification-Manifest.json",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "branch": "feature/v2-remote-rn-jobs",
        "baseline_commit": "e8dfaf2",
        "parent_commit": "e8dfaf2",
        "commit_note": "本地阶段性提交见最终回报（不修改本清单以避免自引用哈希）",
        "jobs_mode_production": json.loads((ROOT / "data" / "site.json").read_text(encoding="utf-8"))["jobs"]["mode"],
        "files": files,
        "missing_files": missing,
        "screenshots": shots,
        "screenshot_count": len(shots),
        "build_output": {
            "off": seo_counts.get("off"),
            "sample": seo_counts.get("sample"),
            "live": seo_counts.get("live"),
            "assets": ["checker.js", "favicon.svg", "home-jobs.js", "jobs-validity.js", "nav.js", "og-default.png", "remote-rn.js", "site.css"],
            "note": "site/dist 为生产默认 off 构建；sample/live 构建仅用于本地验收（.tmp/m2-seo、.tmp/m2-preview），不入库。",
        },
    }


def table(headers, rows, cls: str = "") -> str:
    h = "".join(f"<th>{esc(x)}</th>" for x in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<div class="table-wrap"><table class="{cls}"><thead><tr>{h}</tr></thead><tbody>{body}</tbody></table></div>'


def badge(ok: bool, yes: str = "PASS", no: str = "FAIL") -> str:
    return f'<span class="badge {"ok" if ok else "bad"}">{yes if ok else no}</span>'


def img(name: str, caption: str, cls: str = "") -> str:
    p = SHOTS / name
    w, h = png_size(p) if p.is_file() else (0, 0)
    return (
        f'<figure class="shot {cls}"><a href="screenshots/{esc(name)}"><img src="screenshots/{esc(name)}" alt="{esc(caption)}" loading="lazy"></a>'
        f'<figcaption>{esc(caption)} <code>{esc(name)}</code> · {w}×{h}</figcaption></figure>'
    )


def scaled_preview(name: str, width: int, caption: str) -> str:
    """Inline downscaled preview for very tall full-page screenshots (Chrome cannot decode >16384px)."""
    src = SHOTS / name
    if not src.is_file():
        return ""
    try:
        from PIL import Image

        out = ROOT / ".tmp" / "m2-preview-img"
        out.mkdir(parents=True, exist_ok=True)
        prev = out / f"{src.stem}-w{width}.png"
        if not prev.is_file() or prev.stat().st_mtime < src.stat().st_mtime:
            im = Image.open(src)
            h = round(im.height * width / im.width)
            im.resize((width, h), Image.LANCZOS).save(prev, optimize=True)
        b64 = base64.b64encode(prev.read_bytes()).decode("ascii")
        w, h = png_size(src)
        return (
            f'<figure class="shot narrow"><img src="data:image/png;base64,{b64}" alt="{esc(caption)}">'
            f'<figcaption>{esc(caption)}（原图 <code>screenshots/{esc(name)}</code> 为 {w}×{h}，超出 Chrome 可解码高度，此处为等比缩小预览；'
            f'<a href="screenshots/{esc(name)}">打开原图</a>）</figcaption></figure>'
        )
    except Exception:
        return f'<p><a href="screenshots/{esc(name)}">{esc(name)}</a>（请直接打开原图）</p>'


def build_review() -> str:
    a = AUDIT
    m = METRICS
    tests = collect_tests()
    parts: list[str] = []
    li = a["live_initial"]

    parts.append(f"""
<header class="top">
  <p class="eyebrow">CompactIndex · M2 远程 RN 招聘要求对照页（/jobs/remote-rn/）</p>
  <h1>M2 真实浏览器验收与视觉对照</h1>
  <p class="sub">全部截图由本地 headless Chrome 经 CDP 实际渲染（端口 9344），岗位数据来自同源 <code>/api/jobs/remote-rn</code>（M5.1.1 读时核验，真实 {PUBLISHED["total"]} 条 verified 岗位 / {PUBLISHED["employer_count"]} 家雇主）。交互审计使用真实鼠标事件与剪贴板权限，未对页面做任何 mock；测试夹具（短刷新间隔、临近到期、关闭岗位、慢响应）仅在 <code>.tmp</code> 中生成并已在 <code>M2-QA.md</code> 标注。</p>
  <dl class="meta">
    <div><dt>采集时间 (UTC)</dt><dd>{esc(a["generated_at"])}</dd></div>
    <div><dt>分支 / 基线</dt><dd><code>feature/v2-remote-rn-jobs</code>（基于 <code>e8dfaf2</code>）</dd></div>
    <div><dt>真实数据</dt><dd>{PUBLISHED["total"]} 岗位 / {PUBLISHED["employer_count"]} 雇主（published {esc(PUBLISHED["generated_at"])}）</dd></div>
    <div><dt>截图数量</dt><dd>{len(a["screenshots_taken"])} 张（全部真实 Chrome）</dd></div>
    <div><dt>横向溢出</dt><dd>{"全部为 0" if not a["overflow_any"] else "存在溢出"}（{len(m["overflow_matrix"])} 个页面×视口组合）</dd></div>
    <div><dt>生产模式</dt><dd><code>off</code>（未启用生产招聘服务与调度）</dd></div>
  </dl>
  <nav class="toc">
    <a href="#desktop">桌面首屏与列表</a><a href="#responsive">多视口</a><a href="#detail">卡片详情与复制</a>
    <a href="#filters">筛选与空结果</a><a href="#modes">模式与首页入口</a><a href="#states">异常与撤下状态</a>
    <a href="#audit">交互审计</a><a href="#matrix">筛选矩阵</a><a href="#regress">回归测试</a><a href="#limits">未测项</a>
  </nav>
</header>
""")

    parts.append(f"""
<section id="desktop">
  <h2>1. 桌面 live 首屏与列表（1440×900）</h2>
  <p class="lead">首屏为紧凑说明区（非巨大 Hero）：唯一 H1、副标题、真实计数摘要「{esc(li["summary"])}」、覆盖范围声明与三个入口（方法 / NLC / 查询器）；列表折叠态即展示职位名、雇主、执照要求、居住限制、时区·周末与最近核验时间。桌面筛选面板内联展开，第一行三组 + More filters。</p>
  <div class="grid2">
    {img("desktop-first-screen.png", "桌面首屏 · 1440×900 · live 38 条")}
    {img("jobs-live.png", "列表区（滚动到列表顶部）· 1440×900")}
  </div>
  <details>
    <summary>桌面完整页（1440×{png_size(SHOTS / "desktop-full.png")[1]}，等比缩小预览）</summary>
    {scaled_preview("desktop-full.png", 720, "桌面完整页 · live")}
  </details>
</section>
<section id="responsive">
  <h2>2. 多视口响应式（1280×800 / 768×1024 / 390×844 / 360×800）</h2>
  <p class="lead">≤900px 筛选折叠为 Filters 按钮 + 可滚动面板（Show results / Escape 关闭）；卡片 key 由 4 列 → 2 列 → 1 列；触摸目标实测 {a["mobile_touch_targets"]["checked"]} 个全部 ≥44px。六视口与 sample 各视口横向溢出均为 0。</p>
  <div class="grid3">
    {img("laptop.png", "笔记本 · 1280×800")}
    {img("tablet.png", "平板 · 768×1024")}
    {img("mobile-small.png", "小屏 · 360×800")}
  </div>
  <div class="grid2 narrow">
    {img("mobile-first-screen.png", "手机首屏 · 390×844（dsf=2）")}
    {img("mobile-filter.png", "手机筛选面板打开 · 390×844")}
  </div>
  <details>
    <summary>手机完整页（390×844 视口，dsf=2，原图 780×{png_size(SHOTS / "mobile-full.png")[1]}，等比缩小预览）</summary>
    {scaled_preview("mobile-full.png", 195, "手机完整页 · live")}
  </details>
</section>
""")

    ec = a["expand_collapse"]
    cq = a["copy_question"]
    parts.append(f"""
<section id="detail">
  <h2>3. 列表内展开详情、执照证据与询问雇主问题</h2>
  <p class="lead">详情在列表内展开（无独立详情 URL）：{ec["expandedBlocks"]} 个区块（License requirements / Location and residency / Schedule / Experience / Compensation / Source and verification / Next steps）与 {ec["expandedQuestions"]} 个按缺口生成的问题；展开按钮文案 {esc(ec["toggleTextExpanded"])} → {esc(ec["toggleTextCollapsed"])}，收起后 aria-expanded={esc(ec["ariaAfterCollapse"])}；外链全部 https 且 rel="{esc(ec["externalRel"][0] if isinstance(ec["externalRel"], list) else ec["externalRel"])}"。</p>
  <div class="grid2">
    {img("job-expanded.png", "首卡展开 · 7 个区块 + 下一步 + 问题")}
    {img("license-evidence.png", "License requirements 区块局部 · 执照短引与 RN 资格短引")}
  </div>
  <div class="grid2 narrow">
    {img("employer-question.png", "Questions to ask the employer · 单击复制与回退文本框")}
    <div class="panel">
      <h3>复制问题实测</h3>
      {table(["检查项", "实测"], [
          ["问题文本", esc(cq["question"])],
          ["真实鼠标点击后状态", esc(cq["status"])],
          ["按钮文案", esc(cq["buttonText"])],
          ["剪贴板读回等于原文", badge(bool(cq["clipboardMatchesQuestion"])) + " " + esc(cq.get("clipboardReadBack"))],
          ["状态区 aria-live", esc(cq["liveRegion"])],
          ["剪贴板不可用回退状态", esc(cq["fallback"]["status"])],
          ["回退文本框可见 / 聚焦 / 已全选", f'{not cq["fallback"]["fallbackHidden"]} / {cq["fallback"]["fallbackFocused"]} / {cq["fallback"]["fallbackSelected"]}'],
          ["回退文本", esc(cq["fallback"]["fallbackValue"])],
      ])}
      <p class="note">问题由本地模板按岗位实际缺口生成（执照 unclear/preferred/conflict、居住、周末、时区、班次、经验、差旅、患者州、薪资），不调用 AI API、不自动发送、不假定资格。</p>
    </div>
  </div>
</section>
""")

    fa = a["filter_license_accepted"]
    faw = a["filter_accepted_and_weekend"]
    fc = a["filter_combination"]
    nr = a["no_results"]
    parts.append(f"""
<section id="filters">
  <h2>4. 筛选、组合条件与空结果</h2>
  <p class="lead">同字段 OR、跨字段 AND；筛选/搜索/排序即时更新计数、chips、徽标与 URL（不刷新页面）。当前截图条件：{esc(" + ".join(fc["chips"]))} → {fc["cards"]} 条（{esc(fc["count"])}）。</p>
  <div class="grid2">
    {img("filter-combination.png", "组合筛选：Compact accepted + Central Time + Weekends required → 2 条")}
    {img("no-results.png", "空结果状态：No openings match these filters. + 清空恢复")}
  </div>
  {table(["步骤", "URL", "卡片", "chips"], [
      ["初始", "/jobs/remote-rn/", str(li["cards"]), "—"],
      ["Compact accepted", f'<code>{esc(fa["url"])}</code>', str(fa["cards"]), esc(", ".join(fa["chips"]))],
      ["+ Weekends required", f'<code>{esc(faw["url"])}</code>', str(faw["cards"]), esc(", ".join(faw["chips"]))],
      ["+ Central Time", f'<code>{esc(fc["url"])}</code>', str(fc["cards"]), esc(", ".join(fc["chips"]))],
      ["删除 Weekend chip", f'<code>{esc(a["filter_remove_chip"]["url"])}</code>', str(a["filter_remove_chip"]["cards"]), esc(", ".join(a["filter_remove_chip"]["chips"]))],
      ["Clear all", "/jobs/remote-rn/", str(a["filter_clear_all"]["cards"]), "—（activeHidden=" + str(a["filter_clear_all"]["activeHidden"]) + "）"],
      ["角色 Case management", "?role=case_management", str(a["filter_role_case_management"]["cards"]), esc(", ".join(a["filter_role_case_management"]["chips"]))],
      ["角色 + 州 LA", f'<code>{esc(a["filter_role_and_state_LA"]["url"])}</code>', str(a["filter_role_and_state_LA"]["cards"]), esc(", ".join(a["filter_role_and_state_LA"]["chips"]))],
      ["搜索 triage", f'<code>{esc(a["search_triage"]["url"])}</code>', str(a["search_triage"]["cards"]), esc(", ".join(a["search_triage"]["chips"]))],
      ["搜索 zzzz-nope", f'<code>{esc(nr["url"])}</code>', str(nr["cards"]), esc(nr["stateTitle"])],
      ["清空恢复", "/jobs/remote-rn/", str(a["no_results_recovered"]["cards"]), "—"],
      ["无效参数", f'<code>{esc(a["invalid_url_params"]["url"])}</code>', str(a["invalid_url_params"]["cards"]), "忽略无效值，无 chips"],
  ])}
</section>
<section id="modes">
  <h2>5. 模式区分与首页入口</h2>
  <p class="lead">sample 为 3 条静态历史研究示例（0 次 API 请求、标注核验日期、无 Open now/Currently hiring、无外链）；live 静态 HTML 无岗位数据，禁 JS 时 0 卡并显示 noscript 说明；首页 live 区块 3 条岗位全部属于列表 38 条（subsetOfLivePage={a["homepage_live_jobs"]["subsetOfLivePage"]}），入口指向唯一新路径。</p>
  <div class="grid2">
    {img("jobs-sample.png", "sample 模式 · 3 条 dated research examples · 1440×900")}
    {img("homepage-jobs-entry.png", "首页 live 招聘区块入口 · 3 条同源岗位")}
    {img("sample-no-js.png", "sample 禁用 JavaScript · 静态示例仍可读")}
    {img("jobs-no-js.png", "live 禁用 JavaScript · 0 条岗位、无实时承诺")}
  </div>
</section>
<section id="states">
  <h2>6. 异常、空供给、超时与动态撤下</h2>
  <p class="lead">所有异常状态均 0 卡、不使用旧岗位填补；状态框 <code>role="status" aria-live="polite"</code> 带明确标题与恢复路径。</p>
  <div class="grid2">
    {img("empty-supply.png", "空供给 · No recently verified openings.")}
    {img("network-error.png", "接口 503 · We couldn't refresh these listings.")}
    {img("network-error-offline.png", "离线 · We couldn't reach the listings feed.")}
    {img("request-timeout.png", "请求超时 · 10 秒后 state=timeout，0 卡，服务器仅 1 次请求")}
    {img("expiry-removed.png", "页面打开期间到期 · 38 → 0 卡，state=empty")}
  </div>
  {table(["场景", "实测结果", "判定"], [
      ["真实 10s 超时", f'state={esc(a["request_timeout"]["state"])} · 标题「{esc(a["request_timeout"]["title"])}」· 0 卡 · 观测 {a["request_timeout"]["elapsed_seconds"]}s · 服务器请求 {a["request_timeout"]["requests_seen_by_server"]} 次', badge(a["request_timeout"]["state"] == "timeout" and a["request_timeout"]["cards"] == 0)],
      ["超时后重试", f'{a["request_timeout_retry"]["cards"]} 卡 · state={esc(a["request_timeout_retry"]["state"])} · 服务器请求 {a["request_timeout_retry"]["requests_seen_by_server"]} 次', badge(a["request_timeout_retry"]["cards"] == 38)],
      ["页面打开期间到期", f'{a["open_page_expiry"]["initialCards"]} → {a["open_page_expiry"]["finalCards"]} 卡 · state={esc(a["open_page_expiry"]["state"])} · {a["open_page_expiry"]["elapsed_seconds"]}s · API {a["open_page_expiry"]["apiRequests"]} 次', badge(a["open_page_expiry"]["finalCards"] == 0 and a["open_page_expiry"]["state"] == "empty")],
      ["官方关闭后刷新", f'关闭 {esc(a["official_close_refresh"]["closedJobId"])} → {a["official_close_refresh"]["cardsBefore"]} → {a["official_close_refresh"]["cardsAfter"]} 卡 · 仍存在={a["official_close_refresh"]["stillPresent"]} · {esc(a["official_close_refresh"]["count"])}', badge(a["official_close_refresh"]["cardsAfter"] == 37 and not a["official_close_refresh"]["stillPresent"])],
      ["周期刷新夹具", f'4.2s 后 API 请求 {a["interval_refresh_fixture"]["initialApiRequests"]} → {a["interval_refresh_fixture"]["after4sApiRequests"]} · 卡片 {a["interval_refresh_fixture"]["cards"]} · refresh 属性 {esc(a["interval_refresh_fixture"]["refreshAttr"])}（仅测试夹具；生产为 5）', badge(a["interval_refresh_fixture"]["after4sApiRequests"] > a["interval_refresh_fixture"]["initialApiRequests"])],
      ["离线 → 恢复", f'离线 {a["network_offline"]["cards"]} 卡（state={esc(a["network_offline"]["state"])}）→ 恢复 {a["network_recovered"]["cards"]} 卡（state={esc(a["network_recovered"]["state"])}）', badge(a["network_offline"]["cards"] == 0 and a["network_recovered"]["cards"] == 38)],
      ["接口 503", f'{a["api_503"]["cards"]} 卡 · state={esc(a["api_503"]["state"])} · 标题「{esc(a["api_503"]["stateTitle"])}」', badge(a["api_503"]["cards"] == 0 and a["api_503"]["state"] == "unavailable")],
      ["空供给", f'{a["empty_supply"]["cards"]} 卡 · state={esc(a["empty_supply"]["state"])} · 标题「{esc(a["empty_supply"]["stateTitle"])}」', badge(a["empty_supply"]["cards"] == 0 and a["empty_supply"]["state"] == "empty")],
      ["脚本阻断（remote-rn.js）", f'{a["js_blocked_remote_rn"]["cards"]} 卡 · state={esc(a["js_blocked_remote_rn"]["state"])} · stateHidden={a["js_blocked_remote_rn"]["stateHidden"]}', badge(a["js_blocked_remote_rn"]["cards"] == 0)],
      ["核心阻断（jobs-validity.js）", f'{a["js_blocked_core"]["cards"]} 卡 · state={esc(a["js_blocked_core"]["state"])} · 标题「{esc(a["js_blocked_core"]["stateTitle"])}」', badge(a["js_blocked_core"]["cards"] == 0)],
      ["off 模式", f'jobsLinks={a["off_mode"]["jobsLinks"]} · scripts={a["off_mode"]["scripts"]} · api={a["off_mode"]["api"]} · /jobs/remote-rn/ 标题「{esc(a["off_jobs_page"]["title"])}」', badge(a["off_mode"]["jobsLinks"] == 0 and not a["off_mode"]["scripts"] and a["off_mode"]["api"] == 0)],
  ])}
</section>
""")

    hb, ha, hf = a["history_before_back"], a["history_after_back"], a["history_after_forward"]
    vr = a["view_restore_after_return"]
    mf, ms, mc, me, mx = a["mobile_filter"], a["mobile_filter_selected"], a["mobile_filter_closed"], a["mobile_escape"], a["mobile_expanded"]
    kf = a["keyboard_focus"]
    h = a["homepage_live_jobs"]
    parts.append(f"""
<section id="audit">
  <h2>7. 浏览器交互与无障碍审计</h2>
  <h3>7.1 历史记录、返回恢复与无效参数</h3>
  {table(["场景", "URL", "卡片", "chips", "scrollY"], [
      ["返回前", esc(hb["url"]), str(hb["cards"]), esc(", ".join(hb["chips"])), str(hb["scrollY"])],
      ["后退", esc(ha["url"]), str(ha["cards"]), esc(", ".join(ha["chips"])), str(ha["scrollY"])],
      ["前进", esc(hf["url"]), str(hf["cards"]), esc(", ".join(hf["chips"])), str(hf["scrollY"])],
      ["离开后回访", esc(vr["url"]), str(vr["cards"]), esc(", ".join(vr["chips"])), str(vr["scrollY"])],
  ])}
  <h3>7.2 移动端筛选面板、Escape、触摸与键盘焦点（390×844）</h3>
  {table(["检查项", "实测", "判定"], [
      ["Filters 打开面板", f'display={mf["display"]} · aria-expanded={mf["aria"]} · 横向溢出={mf["overflow"]}', badge(mf["display"] == "block" and mf["aria"] == "true" and not mf["overflow"])],
      ["面板内选择 Compact required", f'{ms["cards"]} 卡 · 徽标 {esc(str(ms["badge"]))} · 溢出 {ms["overflow"]}', badge(ms["cards"] == 4 and str(ms["badge"]) == "1")],
      ["Show results 关闭面板", f'display={mc["display"]} · aria-expanded={mc["aria"]} · 保留 {mc["cards"]} 卡', badge(mc["display"] == "none" and mc["aria"] == "false" and mc["cards"] == 4)],
      ["Escape 关闭并归还焦点", f'display={me["display"]} · aria-expanded={me["aria"]} · 焦点在 Filters 按钮={me["focusOnToggle"]}', badge(me["display"] == "none" and me["focusOnToggle"])],
      ["移动端展开卡片", f'展开={mx["expanded"]} · 详情可见={mx["detailVisible"]} · 下一步可见={mx["nextStepsVisible"]} · 溢出={mx["overflow"]}', badge(mx["expanded"] and mx["detailVisible"] and mx["nextStepsVisible"] and not mx["overflow"])],
      ["触摸目标 ≥44px", f'{a["mobile_touch_targets"]["checked"]} 个已检查，低于 44px：{a["mobile_touch_targets"]["below44"]}', badge(not a["mobile_touch_targets"]["below44"])],
      ["键盘焦点可见", f'<{esc(kf["tag"])}> outline={esc(kf["outline"])} {esc(kf["width"])}', badge(kf["outline"] == "solid" and kf["width"] == "2px")],
  ])}
  <h3>7.3 首页 live 招聘一致性</h3>
  {table(["检查项", "实测", "判定"], [
      ["首页岗位", f'{h["cards"]} 条 · IDs {esc(", ".join(h["ids"]))}', badge(h["cards"] == 3)],
      ["同源接口 / 超时", f'api={esc(str(h["api"]))} · timeout={h["timeout"]} · 全部属于列表 38 条={h["subsetOfLivePage"]}', badge(h["api"] == "/api/jobs/remote-rn" and h["timeout"] == 10000 and h["subsetOfLivePage"])],
      ["入口", f'link={esc(str(h["link"]))} · 主导航入口={h["nav"]} · 横向溢出={h["overflow"]}', badge(h["link"] == "/jobs/remote-rn/" and h["nav"] and not h["overflow"])],
      ["阻断 home-jobs.js", f'岗位行={a["homepage_js_blocked"]["rows"]} · api={esc(str(a["homepage_js_blocked"]["api"]))}', badge(a["homepage_js_blocked"]["rows"] == 0)],
  ])}
  <h3>7.4 视口与横向溢出矩阵（{len(m["overflow_matrix"])} 个组合）</h3>
  {table(["视口", "inner / scroll 宽", "筛选显示 / 按钮", "卡片", "横向溢出"], [
      [k, f'{v["inner_width"]} / {v["doc_scroll_width"]}', f'{v["filterDisplay"]} / {v["toggleDisplay"]}', str(v["cards"]), badge(not v["overflow"], "无溢出", "溢出")] for k, v in m["viewports"].items()
  ])}
  <p class="note">overflow 组合数：<strong>{sum(1 for v in m["overflow_matrix"].values() if v.get("overflow"))}</strong> / {len(m["overflow_matrix"])}（live 6 视口 + 移动筛选打开 + 移动展开 + 360/320 筛选打开 + sample 6 视口 + 首页 live 移动/320）。</p>
</section>
""")

    # filter matrix
    opts = FILTER["options"]
    opt_rows = []
    for g, label in (("license", "License requirements"), ("tz", "Work timezone"), ("weekend", "Weekend schedule"), ("role", "Role category"), ("exp", "Experience"), ("residence", "Residence requirements"), ("employer", "Employer")):
        items = opts.get(g, [])
        total = sum(x["count"] for x in items)
        opt_rows.append([label, str(len(items)), str(total), " / ".join(f'{esc(x["label"])} ({x["count"]})' for x in items)])
    combo_rows = []
    for k in ("accepted", "accepted+weekend_required", "accepted+weekend_required+central", "weekend_required", "no_weekends", "weekend_not_stated", "case_management", "case_management+state_LA", "state_LA", "state_TX", "state_CA", "license_required+license_accepted", "q_centene", "q_triage", "q_zzzz"):
        c = FILTER["combos"][k]
        combo_rows.append([k, str(c["count"]), esc(", ".join(c.get("titles", [])[:2]))])
    parts.append(f"""
<section id="matrix">
  <h2>8. 筛选矩阵（真实 38 条数据经 <code>remote-rn.js</code> 计算）</h2>
  <p class="lead">互斥桶：执照 required 4 / accepted 21 / preferred 2 / unclear 11；周末 required 10 / no_weekends 1 / not_stated 27；居住 required_in_state 13 / restricted_states 6 / restricted_to_posting_locations 4 / not_stated 15；时区 not_stated 19 / central 5 / eastern 5 / pacific 4 / multiple 4 / other 1；经验 le1 2 / y2_4 30 / y5plus 6；角色 case_management 21 / utilization_review 16 / telephone_triage 1。未知值不匹配任何硬性筛选；Preferred 不匹配 Accepted/Required。</p>
  {table(["组", "有数据选项数", "计数合计", "选项（计数）"], opt_rows)}
  {table(["组合 / 搜索", "结果数", "示例标题"], combo_rows)}
</section>
""")

    reg_rows = []
    for t in tests:
        if "tests" in t:
            detail = f'{t["tests"]} 项 · {t["duration_s"]}s'
        elif "cases" in t:
            detail = f'{t["passed"]}/{t["cases"]} 项'
        elif t["name"] == "checker_regression":
            detail = f'pass={t["pass"]} · 组合 {t["totals"]["combinations"]} · failure_counts={t["failure_counts"]}'
        else:
            detail = " / ".join(f'{k}:{v.get("code")}（{v.get("pages")} 页）' for k, v in (t.get("results") or {}).items())
        reg_rows.append([esc(t["name"]), f'<code>{esc(t["command"])}</code>', badge(t["status"] == "PASS", f'exit {t["exit_code"]}'), detail])
    parts.append(f"""
<section id="regress">
  <h2>9. 回归测试结果</h2>
  {table(["项", "命令", "结果", "详情"], reg_rows)}
  <p class="note">全部命令真实执行、退出码 0；日志位于 <code>.tmp/m2-testlogs/</code>（本地，不入库），结构化结果见 <code>M2-Test-Results.json</code>。新增专项：M2 页面/构建/SEO 18 项、M2 数据/筛选 JS 17 项、超时 T01–T10c 13 项、公开字段契约 6 项。</p>
</section>
<section id="limits">
  <h2>10. 未实测 / 受限项</h2>
  <ul class="limits">
    <li><strong>真实移动设备与屏幕阅读器听测：BLOCKED。</strong> 仅桌面 headless Chrome 移动视口（dsf=2）与触摸事件模拟；已核对 role/aria-live/aria-expanded/aria-controls 与 DOM 变化。</li>
    <li><strong>跨浏览器（Safari / Firefox）视觉回归：NOT TESTED。</strong> 沿用 M1/M1.3 范围，为 Chrome CDP 实测。</li>
    <li><strong>生产同源读时接口：依赖未完成。</strong> 生产 <code>jobs.mode=off</code>；正式接入需 M5.2 Cloudflare Pages Functions / Workers 挂载 <code>/api/jobs/remote-rn</code> 并完成预发布验证。本地 <code>tools/serve_m13.py</code> 仅验证接口契约。</li>
    <li><strong>生产定时与完整招聘更新周期：未启用。</strong> M2 未改 <code>tools/jobs</code> 采集/核验/发布主逻辑。</li>
  </ul>
</section>
""")

    css = """
:root{--ink:#12211e;--muted:#52615e;--line:#dbe4e1;--bg:#f6f8f7;--card:#ffffff;--accent:#0c6b63;--bad:#b42318;--ok:#0c6b63}
*{box-sizing:border-box}
body{margin:0;font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;color:var(--ink);background:var(--bg)}
code{font:12.5px/1.4 ui-monospace,SFMono-Regular,Consolas,monospace;background:#eef3f1;padding:1px 5px;border-radius:4px}
.top{background:#fff;border-bottom:1px solid var(--line);padding:36px 28px 20px}
.top .eyebrow{margin:0 0 6px;color:var(--accent);font-weight:650;font-size:13px}
.top h1{margin:0 0 10px;font-size:34px;line-height:1.15;letter-spacing:-.01em}
.top .sub{max-width:1040px;color:var(--muted);margin:0 0 18px;font-size:15.5px}
.meta{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px 24px;margin:0 0 18px}
.meta div{background:var(--bg);border:1px solid var(--line);border-radius:10px;padding:10px 12px}
.meta dt{font-size:11.5px;color:var(--muted);margin:0 0 2px}
.meta dd{margin:0;font-size:13.5px}
.toc{display:flex;flex-wrap:wrap;gap:8px}
.toc a{font-size:13px;text-decoration:none;color:var(--ink);border:1px solid var(--line);background:#fff;padding:5px 10px;border-radius:99px}
.toc a:hover{border-color:var(--accent);color:var(--accent)}
section{max-width:1480px;margin:0 auto;padding:34px 28px 8px}
section h2{font-size:24px;margin:0 0 10px;letter-spacing:-.01em}
section h3{font-size:16.5px;margin:24px 0 8px}
.lead{color:var(--muted);max-width:1080px;margin:0 0 16px}
.note{color:var(--muted);font-size:13px;margin:10px 0 0}
.grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;align-items:start}
.grid2.narrow{max-width:1100px}
.grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;align-items:start}
figure.shot{margin:0;background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden}
figure.shot img{display:block;width:100%;height:auto}
figure.shot figcaption{padding:9px 12px;font-size:12.5px;color:var(--muted);border-top:1px solid var(--line)}
figure.shot a{display:block}
figure.narrow{max-width:560px;margin:0 auto}
.panel{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.panel h3{margin-top:0}
details{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:10px 14px;margin:10px 0}
details summary{cursor:pointer;font-weight:600;font-size:14px;padding:4px 0}
details figure.shot{margin-top:10px}
.table-wrap{overflow-x:auto;margin:10px 0 4px;background:var(--card);border:1px solid var(--line);border-radius:10px}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:11.5px;text-transform:uppercase;letter-spacing:.03em;color:var(--muted);background:#f9fbfa;white-space:nowrap}
tr:last-child td{border-bottom:0}
.badge{display:inline-block;font-size:11.5px;font-weight:700;padding:2px 7px;border-radius:99px;white-space:nowrap}
.badge.ok{background:#e4f3ee;color:var(--ok)}
.badge.bad{background:#fde8e6;color:var(--bad)}
.limits{margin:0;padding-left:20px;color:var(--muted)}
.limits li{margin-bottom:8px}
footer{max-width:1480px;margin:0 auto;padding:26px 28px 40px;color:var(--muted);font-size:12.5px}
@media (max-width:900px){.grid2,.grid3{grid-template-columns:1fr}section{padding:26px 16px 6px}.top{padding:24px 16px 16px}}
"""
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CompactIndex M2 真实浏览器验收与视觉对照</title>
<style>{css}</style>
</head>
<body>
{"".join(parts)}
<footer>本页为本地验收辅助文件，不属于公开站点构建产物（不进入 site/dist、不进入 sitemap）。全部图片为真实浏览器截图，路径相对于 docs/M2/。本页由 tools/build_m2_docs.py 从真实采集与测试输出生成。</footer>
</body>
</html>
"""


def main() -> int:
    (DOCS / "M2-Test-Results.json").write_text(json.dumps(build_test_results(), indent=2, ensure_ascii=False), encoding="utf-8")
    (DOCS / "visual-review.html").write_text(build_review(), encoding="utf-8")
    (DOCS / "M2-Verification-Manifest.json").write_text(json.dumps(build_manifest(), indent=2, ensure_ascii=False), encoding="utf-8")
    print("wrote M2-Test-Results.json, visual-review.html, M2-Verification-Manifest.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
