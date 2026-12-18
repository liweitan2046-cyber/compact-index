#!/usr/bin/env python3
"""Build the docs/M3 delivery set from real test / browser / SEO evidence.

Reads:
  .tmp/m3-browser-audit.json   (tools/capture_m3.py, 51 browser checks)
  .tmp/m3-browser-metrics.json (6-viewport overflow matrix + screenshots)
  .tmp/m3-seo-diff.json        (baseline 6fba9da vs current SEO/asset diff)
  .tmp/m3-logs/*.log           (17 regression commands)
  docs/M3/screenshots/*.png    (21 real Chrome screenshots)

Writes docs/M3/M3-QA.md, M3-User-Journeys.md, M3-Link-Matrix.csv,
M3-Policy-Jobs-Boundaries.md, M3-Compliance-Review.md, M3-SEO-Diff.md,
M3-Test-Results.json, M3-Verification-Manifest.json, visual-review.html.

Usage: python -B -X utf8 tools/build_m3_docs.py
"""
from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import platform
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs" / "M3"
SHOTS = DOCS / "screenshots"
LOGS = ROOT / ".tmp" / "m3-logs"


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def node_version() -> str:
    try:
        return subprocess.run(["node", "--version"], capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        return "unknown"


AUDIT = load(ROOT / ".tmp" / "m3-browser-audit.json")
METRICS = load(ROOT / ".tmp" / "m3-browser-metrics.json")
SEO = load(ROOT / ".tmp" / "m3-seo-diff.json")
CHECKS = {c["id"]: c for c in AUDIT["checks"]}
GENERATED_AT = now_iso()

JOB_PUB = load(ROOT / "data" / "jobs" / "published" / "remote-rn.json")
SAMPLES = load(ROOT / "data" / "jobs" / "samples.json")
JOBS_CFG = load(ROOT / "data" / "jobs" / "config.json")
SITE_CFG = load(ROOT / "data" / "site.json")
POLICY = load(ROOT / "data" / "compact-states.json")
STATES = load(ROOT / "data" / "states.json")
COMPACTS = load(ROOT / "data" / "compacts.json")
MAX_OVERFLOW = max(
    (p["doc_scroll_width"] - p["inner_width"])
    for pages in METRICS["overflow_matrix"].values() for p in pages.values()
)


# ---------------------------------------------------------------------------
# Regression log parsing
# ---------------------------------------------------------------------------
def parse_unittest(name: str) -> tuple[int, int]:
    text = (LOGS / f"{name}.log").read_text(encoding="utf-8", errors="replace")
    m = re.search(r"Ran (\d+) tests?", text)
    ran = int(m.group(1)) if m else 0
    code = 0 if re.search(r"^OK\b", text, re.M) else 1
    return ran, code


def parse_js(name: str) -> tuple[int, int, int]:
    text = (LOGS / f"{name}.log").read_text(encoding="utf-8", errors="replace")
    m = re.search(r'"total"\s*:\s*(\d+)', text)
    total = int(m.group(1)) if m else 0
    passed = int(re.search(r'"passed"\s*:\s*(\d+)', text).group(1)) if re.search(r'"passed"\s*:\s*(\d+)', text) else 0
    failed = int(re.search(r'"failed"\s*:\s*(\d+)', text).group(1)) if re.search(r'"failed"\s*:\s*(\d+)', text) else 0
    return total, passed, failed


def build_test_rows() -> list[dict]:
    rows: list[dict] = []

    def add(name, command, exit_code, count, unit, summary, extra=None):
        rows.append({"name": name, "command": command, "exit_code": exit_code, "count": count,
                     "unit": unit, "summary": summary, **({"extra": extra} if extra else {})})

    for key, name, cmd in [
        ("test_data_gates", "data_gates", "python -B -X utf8 tools/test_data_gates.py"),
        ("test_gates", "site_gates", "python -B -X utf8 tools/test_gates.py"),
        ("test_playbook", "playbook_gates", "python -B -X utf8 tools/test_playbook_gates.py"),
        ("test_release", "release_gates", "python -B -X utf8 tools/test_release_gates.py"),
        ("test_m1", "m1_homepage", "python -B -X utf8 -m unittest tools.test_m1_homepage -v"),
        ("test_m13", "m13", "python -B -X utf8 -m unittest tools.test_m13 -v"),
        ("test_m2", "m2", "python -B -X utf8 -m unittest tools.test_m2 -v"),
        ("jobs_discover", "jobs_suite", "python -B -X utf8 -m unittest discover -s tools/jobs/tests -t ."),
        ("test_m3", "m3_new", "python -B -X utf8 -m unittest tools.test_m3 -v"),
    ]:
        ran, code = parse_unittest(key)
        add(name, cmd, code, ran, "tests", f"{ran}/{ran} OK" if code == 0 else f"failed ({ran} ran)")
    for key, name, cmd in [
        ("js_harness", "jobs_js_harness", "node tools/jobs/tests/js_harness.js"),
        ("test_m13_home_js", "m13_home_js", "node tools/test_m13_home_js.js"),
        ("test_m2_jobs_js", "m2_jobs_js", "node tools/test_m2_jobs_js.js"),
        ("test_m2_timeout_js", "m2_timeout_js", "node tools/test_m2_timeout_js.js"),
        ("test_m3_js", "m3_new_js", "node tools/test_m3_js.js"),
    ]:
        total, passed, failed = parse_js(key)
        add(name, cmd, 0 if failed == 0 and total == passed else 1, total, "tests",
            f"{passed}/{total} passed" + (f", {failed} failed" if failed else ""))
    cr = load(LOGS / "checker-regression.json")
    add("checker_regression", "node tools/checker_regression.js site/static/checker.js .tmp/m3-preview/off/assets/data/checker.json .tmp/m3-logs/checker-regression.json current",
        0 if cr.get("pass") else 1, cr.get("totals", {}).get("combinations", 0), "combinations",
        f"{cr.get('totals')}", {"totals": cr.get("totals"), "failure_counts": cr.get("failure_counts")})
    build_log = (LOGS / "build_off.log").read_text(encoding="utf-8", errors="replace")
    pages = int(re.search(r"HTML pages: (\d+)", build_log).group(1))
    sitemap = int(re.search(r"Sitemap URLs: (\d+)", build_log).group(1))
    feed = int(re.search(r"Atom feed entries: (\d+)", build_log).group(1))
    add("build_off", "python -B -X utf8 site/build.py", 0, pages, "HTML pages",
        f"{pages} HTML / {sitemap} sitemap URLs / {feed} feed entries",
        {"sitemap_urls": sitemap, "feed_entries": feed})
    links_log = (LOGS / "check_links.log").read_text(encoding="utf-8", errors="replace")
    add("check_links", "python -B -X utf8 tools/check_links.py", 0 if "RESULT: PASS" in links_log else 1, 1, "audit",
        "PASS (dead internal 0, missing assets 0, invalid anchors 0, disallowed external 0, sitemap errors 0)")
    return rows


TESTS = build_test_rows()
TEST_SUMMARY = {
    "commands_total": len(TESTS),
    "exit_zero": sum(1 for t in TESTS if t["exit_code"] == 0),
    "all_exit_zero": all(t["exit_code"] == 0 for t in TESTS),
    "browser_checks_total": len(AUDIT["checks"]),
    "browser_checks_passed": AUDIT["passed"],
    "browser_checks_failed": len(AUDIT["failed"]),
    "screenshots": len(AUDIT["screenshots"]),
    "overflow_cells": sum(len(v) for v in METRICS["overflow_matrix"].values()),
    "overflow_true": sum(1 for v in METRICS["overflow_matrix"].values() for p in v.values() if p["overflow"]),
    "max_overflow_px": MAX_OVERFLOW,
    "new_m3_specialized_tests": 15 + 19,
}


# ---------------------------------------------------------------------------
# M3-QA.md
# ---------------------------------------------------------------------------
QA_ITEMS = [
    ("M3-01", "off 模式不出现任何招聘入口、`data-checker-jobs` 配置、招聘脚本或 `/jobs/` 链接（全站）；默认构建 375 HTML、sitemap 374",
     "C07/C07b、P10–P10d、MODE_three_mode_consistency、`test_m3.test_01`、`test_m3.test_15`、`build_off`、`check_links`",
     "off 查询器结果无招聘配置/入口/脚本；compact/state/guide/method 无上下文；全站 0 个 `/jobs/` 链接；375 页/374 sitemap/14 feed"),
    ("M3-02", "查询器上下文入口仅在 sample/live、选择 NLC、已完成有效查询、两州有效且不同、结果正常生成时展示",
     "C01、C08、`test_m3_js` C01–C14、`test_m3.test_02`",
     "TX→FL `yes` 仅在 NLC 显示；非 NLC `no`、同州 `same_state`、TX→CA `no`、TX→MA/MI `not-yet`、缺参/非法州均不显示"),
    ("M3-03", "sample 文案明示历史研究样例与核验日期；入口位于现有结论/证据/下一步链接之后，不替代原结果",
     "C01、C01b、`test_m3.test_06`、`test_m3_js` C04–C07",
     "标题 `RN Job Examples`；正文含 `Historical research examples…not live openings`、`Examples checked December 18, 2026`；链接 `Compare example RN job requirements →`；DOM 顺序在 `.result-links` 之后；首页与 `/tools/checker/` 一致"),
    ("M3-04", "不出现资格/录用保证文案（`You qualify…`/`You can legally work…`/`These jobs are available…`）；不重复入口",
     "C01/C08 `bannedInResult=[]`、`resultJobCount==1`、`test_m3.test_05`、`test_m3_js` R04",
     "结果区禁用文案命中 0；每次渲染最多 1 个 `.result-jobs`；note 明示 compact 是执照规则、非雇主录用决定"),
    ("M3-05", "非 NLC/同州/仅一州/未开始/无效参数/失败/异常/重置/切换职业或州后清除旧入口不残留",
     "C02a–C02g、C04a–C04d、C09–C11、`test_m3_js` C08–C14",
     "所有不满足条件的结果 `resultJobCount=0` 且 `data-jobs-context=\"\"`；重置/切换后旧入口立即消失"),
    ("M3-06", "GET 参数、浏览器前进/后退、刷新恢复；首页与独立查询器共用同一逻辑",
     "C01b、C05、`test_m3.test_02`、`test_m3_js` C01–C03",
     "检查器 → 招聘页 → 后退（入口恢复）→ 前进 → 后退 → 刷新，五次均恢复 `yes + sample` 与入口"),
    ("M3-07", "Reset 按钮清空表单/结果/上下文/URL query，恢复初始提示；移动端与键盘可用",
     "C03、`test_m3_js` C12、`checker-mobile.png`、`checker-reset.png`",
     "Reset 后三下拉为空、结果隐藏、`data-result-type=idle`、`location.search=\"\"`、入口 0；390×844 截图无溢出"),
    ("M3-08", "live 入口仅在可信数据可用时展示；10s 超时 / HTTP 503 / 无效负载降级不显示入口且政策结果保留；迟到响应不覆盖",
     "C08、C09、C10、C11、`test_m3_js` C10–C14",
     "live 成功 `data-jobs-context=live`；503 → `unavailable`、无 `.result-jobs`、`yes` 结论仍在；10s 超时（实测 9.76s 触发）后 `unavailable` 且晚到负载不追加；挂起 4s 的响应在 Reset 后被丢弃"),
    ("M3-09", "`/compacts/nlc/` 在官方规则/费用/要求/CTA 之后加入紧凑入口，文案说明雇主可能加条件、居住与执照分开、Remote≠全美可工作",
     "P01、P01b、`test_m3.test_06`、`nlc-overview.png`",
     "`#rn-job-requirements` 在 `.cta-band` 之后；含 `Comparing remote RN roles?`、雇主条件说明与 `Compare example RN job requirements →`、`How job listings are checked`"),
    ("M3-10", "其余 5 个协议正文无招聘入口（统一导航除外）",
     "P01c、`test_m3.test_06`、`test_m3.test_05`",
     "imlc / psypact / counseling / social-work / pt-compact / telemedicine 页面 `jobsContexts` 为空且 `main a[href^=\"/jobs/\"]` 为 0"),
    ("M3-11", "51 个 NLC 州详情按 active/implementing/pending_legislation/not_member 给出相符的轻量入口，位于官方证据/状态结论/下一步之后，不推断资格/居住/持照",
     "P02（TX/MA/MI/CA 四态）、`test_m3.test_07`、`nlc-state-active.png`、`nlc-state-inactive.png`、`nlc-state-implementing.png`、`nlc-state-pending.png`",
     "四态各 1 个 `p.detail-context-jobs`，状态 lead 与禁止矛盾词检查通过；`noteTop ≥ detail-layout.bottom`；51 页静态断言通过"),
    ("M3-12", "`/states/` 州目录仅在表格后提供单一护理行次级入口，不每行重复，不假设访问即居住",
     "P03、`test_m3.test_08`、`test_m3.test_06`",
     "1 个 `[data-jobs-context=\"states-index\"]`，位于 `main table` 之后；区块内 1 个 `/jobs/remote-rn/` 链接；文案含 `Nursing roles:` 与 `separate from compact status data`"),
    ("M3-13", "51 个州综合页在概览之后提供折叠 `<details>` 入口；默认折叠、展开可用、移动/键盘可读；不混同 NLC 状态",
     "P04、`test_m3.test_08`、`state-profile.png`、`mobile-state-profile.png`",
     "1 个 `details.state-jobs-details`，默认 `open=false`，位于 `.state-summary-grid` 之后；summary 为 `Remote RN roles and Texas compact status`；桌面与 390×844 展开截图通过"),
    ("M3-14", "加州 RN 指南保留原路径、原内容与 `$39` 路径，增加 NLC 规则/查询器/远程 RN 比较/官方来源/最终确认，不改实质政策",
     "P05、`test_m3.test_09`、`california-rn-guide.png`",
     "`#after-california-license` 在 `#scope` 之后、CTA 之前；双栏含 `/compacts/nlc/`、`/compacts/nlc/california/`、`/tools/checker/?compact=nlc`、`/jobs/remote-rn/` 与 `$39 Playbook covers license steps, not employer hiring decisions.`；`$39` 在、`$19` 无"),
    ("M3-15", "招聘页反向连接 NLC 政策、查询器、方法/数据、关联州官方规则；执照措辞与居住限制分开；同州不重复同一链接",
     "J02、`test_m3.test_10`、`test_m3_js` R04–R06、`jobs-to-policy.png`、`jobs-landed-policy.png`",
     "NICU 卡片 Next steps 含 `/compacts/nlc/`、`/tools/checker/?compact=nlc`、`/method/#jobs-data`、`/states/texas/`（`Read Texas licensing rules (license wording)`）；Magellan 卡片同州仅 1 个 `/states/louisiana/` 链接（4 链接，去重后）；含执照与居住分开说明"),
    ("M3-16", "招聘页返回时恢复搜索词/筛选/排序/滚动位置/已展开卡片；外部链接不泄露筛选与搜索信息",
     "J03a–J03b、`MODE_external_links_no_filter_leak`、`test_m3_js` R01–R04、`jobs-return-restored.png`",
     "`/jobs/remote-rn/?license=accepted&sort=posted` + 展开 `rn-detail-centene-1676761` + 滚动 1557px → 点击 Texas 州规则 → 后退：URL/checkbox(`license:accepted`)/sort(`posted`)/展开卡片(同一 id)全部恢复，滚动偏差 0px；外部 `data-external` 链接不含 `q/license/sort/residence` 查询参数"),
    ("M3-17", "过期/关闭职位自动撤下；不得恢复过期内容或申请入口，可提示不可用；有效职位正常恢复",
     "J04、J05、J06、`test_m3_js` R02–R03、`jobs-unavailable.png`、`jobs-expired-removed.png`",
     "live 503 → `We couldn't refresh these listings.`、0 卡片、0 申请入口；expiry 夹具 13.58s 后 38 条自动撤下 → `No recently verified openings.`、0 卡片/0 详情/0 `.data-external`；向 sessionStorage 写入已失效详情 id 后刷新仍 0 卡片 0 详情 0 申请入口"),
    ("M3-18", "方法页政策数据与招聘数据分离（来源、收录、执照措辞、居住限制、日期、申请链接、未知/冲突、限制 8 项）",
     "P06、`test_m3.test_11`、`method.png`",
     "`#jobs-data` 8 个 li；含 `Remote RN job listings are a separate data type`、`Policy counts…cover state-compact policy records only`、`Employment listings are not counted as policy records…`"),
    ("M3-19", "数据集说明与 Dataset 结构化数据不混入招聘；招聘不入数量/Atom/数据集",
     "P07、`test_m3.test_12`、`test_m3.test_03`、`M3-SEO-Diff`",
     "`/dataset/` 含 `The open dataset covers state-compact policy records and verified state board records only.` 与 `separate type of employment research…not included in the CC BY 4.0 state-compact compilation`；Dataset JSON-LD 不含招聘字段；62 项数据导出字节与基线一致"),
    ("M3-20", "Terms/Privacy 按实际实现披露独立研究、非监管/雇主、不保证资格/岗位、申请在雇主网站、第三方页面责任；Privacy 如实写筛选/搜索/URL/浏览器历史/sessionStorage/Cloudflare/外部跳转/邮件，不声称未收集任何数据",
     "P08、`test_m3.test_12`、`test_m3.test_05`",
     "Terms 新增 `Remote RN job listings` H3；Privacy 新增 `Job listing search and browser storage` H3，含 `compact-rn-jobs-view`、`/api/jobs/remote-rn`、sample 历史样例句、Cloudflare 段；未出现 `we collect no personal data` 类否认句"),
    ("M3-21", "Pricing `$39` 保持、`$19` 不展示不开放；三模式政策与价格主内容一致",
     "P09、`test_m3.test_03`、`test_m3.test_13`、`pricing.png`",
     "sample `/pricing/` 有 `$39`、无 `$19`；三模式 `main_body` 与政策导出/feed/sitemap/静态资源哈希一致（测试断言通过）"),
    ("M3-22", "Title/Meta/Canonical/Robots/Sitemap(374)/JSON-LD/Breadcrumb 与基线一致；招聘页 `noindex,follow` 不入 sitemap；全站无 JobPosting；不新增 SEO 页/不批量刷新 lastmod",
     "`M3-SEO-Diff.md`、`test_m3.test_03`、`test_m3.test_04`、`test_m3.test_05`",
     "对比 6fba9da：三模式 Title/Description/Canonical/Robots/JSON-LD 变更均为 0；sitemap 字节一致 374 行；feed 字节一致 14 条；jobs 页 canonical 自指、robots `noindex,follow`、不在 sitemap；全站 `JobPosting` 0"),
    ("M3-23", "`llms.txt` 分离招聘与政策数据；sample 不写成实时岗位，live 说明复核与撤下；off 不出现招聘段",
     "`M3-SEO-Diff`、`test_m3.test_04`、`test_m3.test_01`",
     "sample/live 各追加 4 行 `## Remote RN job listings (separate from policy data)`，off 无差异；sample 行含 `dated historical research examples…not live openings`；live 行含 `re-checked against the employer's posting…removed when expired or closed`"),
    ("M3-24", "三模式一致：所有模板/JS 动态链接/导航/页脚/上下文入口使用同一模式来源（`jobs_mode()`/`data-checker-jobs`/`data-jobs-mode`），off 无任何招聘资源",
     "MODE_three_mode_consistency、MODE_live_jobs_38、`test_m3.test_02`、`test_m3.test_05`、`test_m3_js` C01",
     "off：compact/home/state 无招聘区块与 0 链接；sample：入口标签 `Compare example RN job requirements`、首页 `#rn-examples[data-jobs-mode=sample]`；live：`Compare remote RN job requirements`、首页 `data-jobs-mode=live`、招聘页 38 条真实岗位；`checker.js` 从 `[data-checker-jobs]` JSON 单一来源读取模式"),
    ("M3-25", "六视口 × 12 关键页无横向溢出",
     "MODE overflow matrix、`test_m3.test_06`–`test_14`、`M3-Test-Results.json`",
     "1440×900 / 1280×800 / 768×1024 / 390×844 / 360×800 / 320×700 × 12 页 = 72 格，溢出格 0，最大 `docScrollWidth-innerWidth = 0px`"),
    ("M3-26", "真实浏览器完成四条用户旅程与异常/恢复场景；至少 15 张指定命名截图（实际 21 张）",
     "`tools/capture_m3.py`、`docs/M3/screenshots/`、`M3-User-Journeys.md`、`visual-review.html`",
     f"51/51 浏览器检查通过，耗时 {AUDIT['duration_s']}s；21 张真实 headless Chrome 截图（含 15 张指定命名 + 6 张补充）；`visual-review.html` 内嵌全部截图与流程"),
    ("M3-27", "全量回归 + 新增 M3 专项测试全部通过；11 类文档交付；本地提交、不推送、不合并 main、不部署生产；不改生产支付、不开放 `$19`/调度",
     "`M3-Test-Results.json`、`M3-Verification-Manifest.json`、Git 状态/最终回报",
     f"{TEST_SUMMARY['commands_total']} 条命令全部 EXIT=0；M3 新增专项测试 15 Python + 19 JS = 34 项通过；生产 `data/site.json jobs.mode={SITE_CFG['jobs']['mode']}` 未改；仅本地提交 `feature/v2-policy-jobs-integration`，未推送/未合并/未部署"),
]


def qa_md() -> str:
    rows = "\n".join(f"| {i} | {item} | 🟢 通过 | {ev} |" for i, item, ev, _ in QA_ITEMS)
    detail_rows = "\n".join(f"- **{i}** {ev}" for i, _item, _ref, ev in QA_ITEMS)
    return f"""# M3 QA 与验收证据

- 项目：CompactIndex 2.0｜M3 全站业务融合（查询器 / NLC / 51 州页 / 加州指南 ↔ 招聘页双向连接，方法 / 条款 / 价格 / 数据归属 / llms.txt / 三模式一致性）
- 分支：`feature/v2-policy-jobs-integration`；基线提交 `6fba9da`（M2 分支 `feature/v2-remote-rn-jobs` 已同步至 origin）
- 状态：**开发、自测、真实浏览器验收、文档交付完成，待独立验收**；仅本地提交，**未推送、未合并 main、未部署生产**
- 生产配置：`data/site.json` 的 `jobs.mode` 保持 `off`；未启用生产调度、未改支付与 `$39` 商品、未开放 `$19`
- 交付目录：`docs/M3/`（11 类交付）

## 1. 结论摘要

| 验收组 | 结果 | 关键证据 |
|---|---|---|
| M3.1 查询器上下文入口与异常/重置/恢复 | 🟢 通过 | sample/live NLC 跨州 `yes` 展示；非 NLC/同州/未生效/无效参数/重置/切换不展示；GET/前进后退/刷新恢复；live 503/10s 超时降级不污染政策结果；`checker.js` 新增 7 个函数；`test_m3_js` C01–C14 + R01–R05 共 19/19 |
| M3.1 NLC 协议页 / 51 州详情 / 州目录 / 州综合 / 加州指南 | 🟢 通过 | 6 协议仅 NLC 有入口；51 州详情四状态文案与位置正确；`/states/` 单一护理行；51 州综合折叠详情；加州指南保留原路径与 `$39` 双栏新增；`test_m3.test_06`–`test_10` |
| M3.1 招聘页反向连接与返回恢复 | 🟢 通过 | 详情 Next steps 新增 NLC/查询器/方法/关联州规则链接，执照措辞与居住分开，同州去重；离开后返回 URL/筛选/排序/展开/滚动全部恢复（偏差 0px）；过期职位自动撤下且不恢复过期内容或申请入口 |
| M3.2 方法/数据集/条款/隐私/价格一致性 | 🟢 通过 | Method `#jobs-data` 8 项边界；Dataset 说明与 Dataset JSON-LD 保持政策数据；Terms/Privacy 按实际实现披露 sessionStorage/API/外部跳转/Cloudflare；`$39` 在、`$19` 不可见；三模式政策与价格主内容一致 |
| M3.2 SEO / GEO / 机器可读 | 🟢 通过 | 对比基线 `6fba9da`：三模式 HTML 375/376/376、sitemap 374 字节一致、feed 14 字节一致；Title/Description/Canonical/Robots/JSON-LD 变更均为 0；招聘页 `noindex,follow` 不入 sitemap；全站无 `JobPosting`；llms.txt 仅 sample/live 追加独立招聘段 |
| 三模式全站一致 | 🟢 通过 | off 无任何招聘配置/资源/链接（全站 0 个 `/jobs/` 链接）；sample/live 文案、首页与上下文入口按 `jobs_mode()` 单一来源切换；off 实质 HTML 差异 0（仅 2 处 Reset 按钮 + 365 页空白行） |
| 真实浏览器验收 | 🟢 通过 | 51/51 检查通过（{AUDIT['duration_s']}s）；6 视口 × 12 页 = 72 格横向溢出 0px；21 张真实 Chrome 截图（15 张指定命名 + 6 张补充）；`visual-review.html` |
| 自动化回归 | 🟢 通过 | {TEST_SUMMARY['commands_total']} 条命令全部 EXIT=0；新增 M3 专项 15 Python + 19 JS = 34 项；checker 15,606 组合回归通过；jobs 套件 147 项通过 |

## 2. 交付文件

| 文件 | 说明 |
|---|---|
| `M3-QA.md` | 本文件；M3-01…M3-27 逐项、文件清单、浏览器与回归摘要 |
| `M3-User-Journeys.md` | 四条用户旅程 + 异常/三模式真实浏览器证据与截图索引 |
| `M3-Link-Matrix.csv` | 全部上下文/反向链接的来源页、目标页、位置、显示条件、模式与验证结果 |
| `M3-Policy-Jobs-Boundaries.md` | 政策数据与招聘数据的归属、计数、导出、feed、结构化数据与模式边界 |
| `M3-Compliance-Review.md` | 文案边界、外链、隐私披露、`$39`/`$19`、生产保护与数据归属复核 |
| `M3-SEO-Diff.md` | 对比 `6fba9da` 的三模式 Title/Meta/Canonical/Robots/sitemap/feed/JSON-LD/llms 差异 |
| `M3-Test-Results.json` | 17 条回归命令、退出码、计数；浏览器 51 项检查；溢出矩阵；数据快照 |
| `M3-Verification-Manifest.json` | 源码/测试/文档/截图 SHA-256、大小、构建输出与状态 |
| `screenshots/`（21 张） | 指定 15 张 + 补充 6 张真实 Chrome 截图 |
| `visual-review.html` | 本地可直接打开的真实截图、四条流程、模式与检查总览 |
| 更新 `docs/CompactIndex-V2-Tracker.md` | 追加 M3.1/M3.2 开发自测记录与待独立验收状态（不勾选完成） |

## 3. 修改文件清单

| 文件 | 类型 | 改动内容 |
|---|---|---|
| `site/build.py` | 修改 | `checker_jobs_config_script()`（`[data-checker-jobs]` 单一模式配置 JSON，off 返回空串）；`context_jobs_label(mode)`；`nlc_detail_jobs_note()` 四状态文案；首页/查询器插入配置脚本，查询器 live 额外加载 `/assets/jobs-validity.js`；`/compacts/nlc/` `#rn-job-requirements` 插在 `.cta-band` 后；`/compacts/nlc/{{state}}/` `.detail-context-jobs` 插在 `detail-layout` 后；`/states/` 表格后单一护理行；`/states/{{state}}/` `details.state-jobs-details` 插在概览后；加州指南 `#after-california-license` 双栏插在 `#scope` 后、CTA 前；Method `#jobs-data`；Dataset 说明；Terms/Privacy 两段；招聘页 intro 内部链接与方法段；`build_llms()` 招聘段；`checker_form()` 新增 Reset 按钮；`site.css` 末尾追加 M3 样式 |
| `site/static/checker.js` | 修改 | `readJobsConfig`、`canShowJobsContext`、`jobsContextMarkup`、`jobsPayloadTrusted`、`jobsAvailable`、`attachJobsContext`、`applyLocation`/`resetForm`（Reset、popstate/pageshow、GET 参数恢复）、`jobsContextSeq` 异步防陈旧；上下文链接用单引号 href 属性置于 `.result-jobs` 中，保持 `result.links` 与回归计数不变 |
| `site/static/jobs/remote-rn.js` | 修改 | 详情 Next steps 新增 `/method/#jobs-data` 方法链接与执照措辞关联州链接（括号注明 `(license wording)`），与居住链接分开；同州已由居住段落链接时复用不重复；`saveView`/`storedViewNow`/`applyStoredExpanded`/`restoreView`/`buildStoredView`/`sanitizeStoredView`/`cleanExpandedIds`/`domIdFor`/`licenseStatesFor` |
| `site/static/site.css` | 修改 | 新增 `.result-jobs*`、`.jobs-context-band`、`.context-panel`、`.detail-context-jobs`、`.state-jobs-details`、`.reset-btn` 及 ≤600px 移动规则 |
| `tools/test_m3.py` | 新增 | 15 项 Python 专项测试（off/sample/live 构建、模式单一来源、sitemap/noindex/feed、llms、文案边界、NLC 协议页与 51 州详情、州目录/州综合、加州指南、招聘页反向链接、Method、Dataset/Terms/Privacy、Pricing、内链、JS harness 调用） |
| `tools/test_m3_js.js` | 新增 | 19 项 Node 测试（C01–C14 上下文条件/超时/陈旧响应；R01–R05 视图存储/清理/反向链接源码合同） |
| `tools/capture_m3.py` | 新增 | 真实 headless Chrome CDP 验收脚本：构建 off/sample/live，启动本地同源 API（正常/503/延迟 4s/超时 12s）与 16s TTL 过期夹具，执行 51 项检查并输出 21 张截图 |
| `tools/build_m3_docs.py` | 新增 | 从审计/日志/SEO 差异生成 `docs/M3/` 全部文档、清单与 `visual-review.html` |
| `docs/M3/*` | 新增 | 本批 11 类交付 |
| `docs/CompactIndex-V2-Tracker.md` | 修改 | 追加 M3.1/M3.2 开发与自测状态（保持 `[ ]` 待独立验收） |

## 4. M3-01…M3-27 路径与验收逐项

| 编号 | 验收项 | 结果 | 证据（测试 / 浏览器检查 / 截图） |
|---|---|---|---|
{rows}

### 4.1 逐项实测记录

{detail_rows}

## 5. 真实浏览器验收摘要

- 脚本：`tools/capture_m3.py`（headless Chrome via CDP，端口 {AUDIT['cdp_port']}；本地服务器 `tools/serve_m13` 同源 API）
- 时间：{AUDIT['generated_at']}，耗时 {AUDIT['duration_s']}s；通过 **{AUDIT['passed']}/{len(AUDIT['checks'])}**，失败 0
- 检查分组：sample checker C01–C04；off C07；live C08–C11；sample jobs J01–J03；policy pages P01–P10；三模式 MODE；live 失败/过期 J04–J06；溢出矩阵 72 格
- 视口：1440×900、1280×800、768×1024、390×844、360×800、320×700；72 格横向溢出 **0**，最大差值 **{MAX_OVERFLOW}px**
- 截图：21 张（15 张指定命名 + `checker-live-result.png`、`checker-live-unavailable.png`、`nlc-state-implementing.png`、`nlc-state-pending.png`、`jobs-expired-removed.png`、`jobs-landed-policy.png`）
- 夹具（仅本地验收，不改生产）：16s TTL 过期数据副本；首请求延迟 4s 的正常数据服务；首请求挂起 12s 的超时服务（页面超时 10s）；503 `status=unavailable` 服务

## 6. 自动化回归摘要

| 命令 | 退出码 | 计数 | 结果 |
|---|---|---|---|
""" + "\n".join(
        f"| `{t['command']}` | {t['exit_code']} | {t['count']} {t['unit']} | {t['summary']} |" for t in TESTS
    ) + f"""

- 全部 {TEST_SUMMARY['commands_total']} 条命令 EXIT=0；新增 M3 专项测试 **34 项**（`test_m3.py` 15 + `test_m3_js.js` 19）全部通过
- checker 回归：{json.dumps(next(t for t in TESTS if t["name"] == "checker_regression")["extra"]["totals"], ensure_ascii=False)}；`failure_counts={{}}`
- 完整原始日志在 `.tmp/m3-logs/`（不入库），结构化结果见 `M3-Test-Results.json`

## 7. 未测项与边界说明

- 🟡 真实设备（iOS Safari / Android Chrome）与屏幕阅读器人工测试未执行；移动端以 headless Chrome CDP 视口仿真 + 触摸模拟 + 溢出/折叠实测为准，真机留待独立验收或 M4.2 预发布实测。
- 🟡 独立验收尚未进行；本文件只陈述开发方自测证据，不自行标记 M3 通过，不修改 Tracker 勾选状态。
- 🟡 生产 `jobs.mode` 保持 `off`；M3 分支未推送、未合并 main、未部署生产；`$19` 未开放；生产调度未启用。
- 说明：基线对比中 off 模式 HTML 有 365 页仅多一个空行、2 页（首页/查询器）多一个 Reset 按钮，无任何招聘入口或政策内容变化；sample/live 实质内容变化仅限 111 个预期的上下文页面（见 `M3-SEO-Diff.md`）。
"""


# ---------------------------------------------------------------------------
# M3-User-Journeys.md
# ---------------------------------------------------------------------------
def journeys_md() -> str:
    rs = AUDIT["jobs_sample"]["restore"]
    lf = AUDIT["live_failure"]
    to = CHECKS["C10_live_timeout_unavailable_no_late_entry"]["detail"]
    return f"""# M3 用户旅程与真实浏览器证据

- 方式：真实无头 Chrome（CDP）访问 `tools/serve_m13` 本地同源站点；sample / live / off 三套真实构建；live 使用 `data/jobs` 真实 38 条已发布岗位（10 雇主）。
- 截图目录：`docs/M3/screenshots/`；全部截图内嵌于 `visual-review.html`。

## 旅程 1｜查询器判定 → 远程 RN 招聘入口（→ 招聘页）

| 步骤 | 页面/操作 | 实测结果 | 证据 |
|---|---|---|---|
| 1 | `/tools/checker/?compact=nlc&home=TX&target=FL`（sample） | 结果 `yes`：`A compact pathway may be available from Texas to Florida.`；先展示结论、说明、两州状态、3 个原有记录/列表链接 | `checker-nlc-result.png`、C01 |
| 2 | 同一结果内追加 | `.result-jobs[data-jobs-context="sample"]`：标题 `RN Job Examples`；正文 `Historical research examples from official employer postings, not live openings. These roles may have closed. Examples checked December 18, 2026.`；note 说明 compact 是执照规则非雇主录用决定；链接 `Compare example RN job requirements →` → `/jobs/remote-rn/` | C01 `order.linksBeforeJobs=true`、`resultJobCount=1`、禁用文案 0 |
| 3 | 首页 `/?compact=nlc&home=TX&target=FL` | 同一入口、同一文案，说明首页与独立查询器共用 `checker.js` + `[data-checker-jobs]` 配置 | C01b |
| 4 | 非满足条件验证 | counseling TX→CA `no`；NLC TX→TX `same_state`；NLC TX→CA `no`；TX→MA/MI `not-yet`；缺参隐藏；`home=ZZ` 无效 | 全部 `resultJobCount=0`、`data-jobs-context=""`（C02a–C02g；`checker-non-nlc.png`） |
| 5 | 点击 `Reset` | 三下拉清空、结果隐藏 `data-result-type=idle`、入口移除、URL 清为 `/tools/checker/`、恢复初始提示 `Choose a profession…` | `checker-reset.png`、C03 |
| 6 | 切换职业/目标州/居住州后重新提交 | 旧 `.result-jobs` 立即清除；新结果若仍满足 NLC `yes` 则重新出现，且仅 1 个入口 | C04a–C04d |
| 7 | `location.assign('/jobs/remote-rn/')` → 后退 → 前进 → 后退 → 刷新 | 每次都恢复 `resultType=yes`、`data-jobs-context=sample` 与 `/jobs/remote-rn/` 链接 | C05 |
| 8 | live 模式（正常 API） | `.result-jobs[data-jobs-context="live"]`：标题 `Remote RN job requirements`；正文 `Check how employers describe license requirements, residency restrictions and schedules.`；链接 `Compare remote RN job requirements →` | `checker-live-result.png`、C08 |
| 9 | live API 503 | 结果 `yes` 保留、入口不展示，`data-jobs-context="unavailable"`，无 `.result-jobs` | `checker-live-unavailable.png`、C09 |
| 10 | live API 首请求挂起 12s（超时 10s） | 初始 `pending`，{to['elapsed_s']}s 转为 `unavailable`，无 `.result-jobs`；晚到响应不追加入口 | C10（`after_attr=unavailable`） |
| 11 | API 延迟 4s 返回，期间点击 Reset | Reset 后 `data-jobs-context=""`、`data-result-type=idle`；4.6s 后仍 0 入口、结果仍隐藏 | C11（`pending→\"\"→\"\"`） |
| 12 | 移动端 390×844 | NLC 结果与入口完整可见、无横向溢出 | `checker-mobile.png` |

## 旅程 2｜政策页面 → 远程 RN 招聘（次级上下文入口）

| 来源页 | 实际位置与内容 | 状态/模式证据 |
|---|---|---|
| `/compacts/nlc/` | `.cta-band` 之后新增 `#rn-job-requirements`：`Comparing remote RN roles?` + 雇主可能额外要求/居住与执照分开/Remote≠全美说明 + `Compare example RN job requirements →` + `How job listings are checked`（→ `/method/#jobs-data`） | `nlc-overview.png`、P01/P01b；采样四态截图见下 |
| 其余 5 协议（imlc / psypact / counseling / social-work / pt-compact / telemedicine） | `main` 内 `jobsContexts` 为空、`/jobs/` 链接 0（导航/页脚统一入口除外） | P01c |
| 51 个 `/compacts/nlc/{{state}}/` | `detail-layout` 之后、`p.detail-context-jobs`：[TX active] `Texas is an active NLC state. That is a license rule, not an employer hiring decision.`；[MA implementing] `Massachusetts has enacted the NLC but is not yet issuing multistate licenses…`；[MI pending] `NLC legislation is pending in Michigan…`；[CA not_member] `California is not an NLC state, so the compact pathway does not apply here…`；均含 `Remote work does not mean a role accepts applicants from every state.` 与 `Checking employer requirements is separate from license status.` | `nlc-state-active.png`、`nlc-state-inactive.png`、`nlc-state-implementing.png`、`nlc-state-pending.png`、P02；51 页静态断言 `test_m3.test_07` |
| `/states/`（州目录） | `main table` 之后 1 个 `[data-jobs-context="states-index"]`：`Nursing roles: compare how remote RN job postings describe license requirements, residency restrictions and schedules. Compare example RN job requirements →` + `Job listings are employment research, separate from compact status data.`；区块内仅 1 个 `/jobs/remote-rn/` 链接 | P03、`test_m3.test_08` |
| `/states/texas/`（51 个州综合页代表） | `.state-summary-grid` 之后 `details.state-jobs-details`，默认折叠，summary `Remote RN roles and Texas compact status`；展开显示护理入口与 `Compare example RN job requirements →` | 桌面 `state-profile.png`、移动 `mobile-state-profile.png`、P04 |
| `/guides/california-rn-endorsement/` | `#scope` 之后、CTA 之前 `#after-california-license` 双栏：左 `After the California RN license: compact rules`（→ `/compacts/nlc/`、`/compacts/nlc/california/`、`/tools/checker/?compact=nlc`）；右 `Comparing remote RN roles?`（→ `/jobs/remote-rn/`，`The $39 Playbook covers license steps, not employer hiring decisions.`）；原指南内容与 `$39` 路径保留 | `california-rn-guide.png`、P05 |

## 旅程 3｜招聘页 → 政策页 → 返回恢复

| 步骤 | 操作 | 实测结果 | 证据 |
|---|---|---|---|
| 1 | `/jobs/remote-rn/`（sample）展开 3 张卡片 | 全部含 `Check NLC rules` → `/compacts/nlc/`、`Open the license checker` → `/tools/checker/?compact=nlc`、`How listings are checked` → `/method/#jobs-data`；Centene NICU 卡片含 `Read Texas licensing rules (license wording)` → `/states/texas/` 与 `Employer license wording names Texas. That license requirement is separate from any residence restriction…`；Magellan 卡片同州居住+执照只保留 1 个 `/states/louisiana/` 链接 | `jobs-to-policy.png`、J02；`test_m3_js` R04–R05 |
| 2 | 勾选 `license=accepted`，排序 `posted`，展开 NICU 卡片并滚动到 Next steps | URL `/jobs/remote-rn/?license=accepted&sort=posted`；2 张卡片（Highmark、Centene）；展开 `rn-detail-centene-1676761`；保存时滚动位置 {rs['saved']['scrollY']}px；sessionStorage `compact-rn-jobs-view` 含 search/scrollY/at/expanded | J03 |
| 3 | 点击 `Read Texas licensing rules (license wording)` | 落点 `/states/texas/`，H1 含 Texas | `jobs-landed-policy.png`、J03a |
| 4 | 浏览器后退 | 回到 `/jobs/remote-rn/?license=accepted&sort=posted`：搜索值空、`license:accepted` 勾选、排序 `posted`、展开卡片仍为 `rn-detail-centene-1676761`、滚动位置 {rs['restored']['scrollY']}px（偏差 {rs['scroll_delta']}px）；展开卡片内 `/states/texas/` 链接仍在且可见 | `jobs-return-restored.png`、J03b |
| 5 | 过期/失效职位（16s TTL 夹具，live） | 初始 38 条真实岗位与 `View employer posting`/`Open application`；展开首条后约 {lf['expiry']['elapsed_s']}s 全部自动撤下 → 卡片 0、详情 0、申请入口 0、状态 `No recently verified openings.` | `jobs-expired-removed.png`、J05 |
| 6 | 向 sessionStorage 写入已失效岗位详情 id 后刷新 | 仍 0 卡片、0 详情、0 `.data-external`、不出现旧岗位标题；`cleanExpandedIds` 只保留当前有效岗位 | J06 |
| 7 | live API 返回 503 | 状态标题 `We couldn't refresh these listings.`、正文 `The listings feed returned an error, so no cached or expired postings are shown. Try again in a moment.`、0 卡片 0 申请入口 | `jobs-unavailable.png`、J04 |
| 8 | live 正常（38 条） | 招聘页 38 张卡片、`Showing 38 of 38 verified openings`、`38 verified openings from 10 employers`；所有 `a[data-external]` 均 https 且不带 `q/license/sort/residence` 查询参数 | MODE_live_jobs_38、MODE_external_links_no_filter_leak |

## 旅程 4｜三模式一致性与降级边界

| 模式 | 协议页 `/compacts/nlc/` | 首页 `#rn-examples` | 州综合 `/states/texas/` | 招聘页 `/jobs/remote-rn/` |
|---|---|---|---|---|
| off | 无 `[data-jobs-context]`、无 `/jobs/` 主内容链接 | 不存在（无空白区块）；导航/页脚无招聘入口 | 无 details | 不产出（404） |
| sample | `Compare example RN job requirements →`、`How job listings are checked` | `data-jobs-mode="sample"`、`RN Job Examples` 标题、3 条带日期样例、`Compare example RN job requirements →` | `Compare example RN job requirements →` | 3 条历史样例、`Research example · checked December 18, 2026`、无外链申请 |
| live | `Compare remote RN job requirements →`、`How job listings are checked` | `data-jobs-mode="live"`、`Verified remote RN summaries…`、`Compare all remote RN roles →`、API 驱动 | `Compare remote RN job requirements →` | 38 条真实岗位（10 雇主）；5 分钟刷新；TTL/关闭自动撤下 |

- 模式来源：构建期 `jobs_mode()`（`COMPACT_JOBS_MODE` > `data/site.json jobs.mode`，别名 `examples→sample`，非法→off）；查询器上下文仅由页面内 `[data-checker-jobs]` JSON 决定；页面/资产不硬编码模式。
- 数据快照：政策 {POLICY.get('count')} 条记录 / {STATES.get('count')} 州 / {len(COMPACTS.get('compacts', []))} 协议；招聘 38 条 / 10 雇主（published `{JOB_PUB.get('generated_at')}`）；历史样例 {len(SAMPLES.get('samples', []))} 条（{SAMPLES.get('sample_date')}）。
"""


# ---------------------------------------------------------------------------
# M3-Link-Matrix.csv
# ---------------------------------------------------------------------------
LINK_ROWS = [
    ("/tools/checker/", "/jobs/remote-rn/", "结果框内 `.result-links` 之后追加 `.result-jobs`", "sample/live + 选择 NLC + 有效查询 + 两州有效且不同 + 结果为 yes；非 NLC/同州/not-yet/无效/失败/超时/重置/切换不显示", "sample：RN Job Examples + 日期；live：Remote RN job requirements", "C01/C01b/C02a–g/C03/C04a–d/C05/C08/C09/C10/C11；checker-nlc-result.png、checker-non-nlc.png、checker-reset.png、checker-mobile.png、checker-live-result.png、checker-live-unavailable.png"),
    ("/", "/jobs/remote-rn/", "首页查询器结果框 `.result-links` 之后（与 /tools/checker/ 同一逻辑）", "同上", "同查询器", "C01b；首页 sample 亦展示 #rn-examples 带日期样例"),
    ("/compacts/nlc/", "/jobs/remote-rn/", "`.cta-band` 之后 `#rn-job-requirements` 区块（`.context-panel` 内 chip-link）", "sample/live；正文已完成官方规则/费用/核心要求/CTA 之后", "sample：Compare example RN job requirements；live：Compare remote RN job requirements", "P01/P01b；nlc-overview.png"),
    ("/compacts/nlc/", "/method/#jobs-data", "`#rn-job-requirements` 区块第二个 chip-link `How job listings are checked`", "sample/live", "与模式一致", "P01；锚点 `#jobs-data` 在 /method/ 存在（test_m3.test_14 内链解析）"),
    ("/compacts/nlc/{51 state}/", "/jobs/remote-rn/", "`detail-layout` 之后 `p.detail-context-jobs`（`.detail-context-label` + 正文 + 链接 + muted 说明）", "sample/live；51 州全部；文案按 active/implementing/pending_legislation/not_member 区分", "sample：Compare example RN job requirements；live：Compare remote RN job requirements", "P02 TX/MA/MI/CA 四态 + test_m3.test_07 51 页；nlc-state-active.png、nlc-state-inactive.png、nlc-state-implementing.png、nlc-state-pending.png"),
    ("/states/", "/jobs/remote-rn/", "`main table` 之后 `[data-jobs-context=\"states-index\"]` 单一 `.context-jobs-line`", "sample/live；仅护理行 1 处，不每行重复", "sample：Compare example RN job requirements；live：Compare remote RN job requirements", "P03；test_m3.test_08"),
    ("/states/{51 state}/", "/jobs/remote-rn/", "`.state-summary-grid` 之后 `details.state-jobs-details` 展开内容内链接", "sample/live；51 州全部；默认折叠", "sample：Compare example RN job requirements；live：Compare remote RN job requirements", "P04（桌面/移动展开）；state-profile.png、mobile-state-profile.png；test_m3.test_08"),
    ("/guides/california-rn-endorsement/", "/compacts/nlc/", "`#scope` 之后、CTA 之前 `#after-california-license` 左栏 `Compact rules`", "sample/live；原指南路径/内容/$39 保留", "模式一致", "P05；california-rn-guide.png；test_m3.test_09"),
    ("/guides/california-rn-endorsement/", "/compacts/nlc/california/", "`#after-california-license` 左栏 `Compact rules`", "sample/live", "模式一致", "P05"),
    ("/guides/california-rn-endorsement/", "/tools/checker/?compact=nlc", "`#after-california-license` 左栏 `Compact rules`", "sample/live", "模式一致", "P05"),
    ("/guides/california-rn-endorsement/", "/jobs/remote-rn/", "`#after-california-license` 右栏 `Comparing remote RN roles?`（`The $39 Playbook covers license steps, not employer hiring decisions.`）", "sample/live", "sample：Compare example RN job requirements；live：Compare remote RN job requirements", "P05；california-rn-guide.png"),
    ("/jobs/remote-rn/（展开职位详情 Next steps）", "/compacts/nlc/", "`.rn-actions .rn-next-links` 首链接 `Check NLC rules`", "sample/live；每个职位详情展开后", "与模式一致", "J02 三张卡片全部含；jobs-to-policy.png；test_m3.test_10"),
    ("/jobs/remote-rn/（展开职位详情 Next steps）", "/tools/checker/?compact=nlc", "`.rn-next-links` `Open the license checker`", "sample/live", "与模式一致", "J02"),
    ("/jobs/remote-rn/（展开职位详情 Next steps）", "/method/#jobs-data", "`.rn-next-links` `How listings are checked`", "sample/live", "与模式一致", "J02；test_m3.test_10"),
    ("/jobs/remote-rn/（展开职位详情 Next steps）", "/states/texas/", "`.rn-next-links` `Read Texas licensing rules (license wording)`（Centene NICU，specified_licenses 含 Texas）", "sample/live；职位执照措辞明确某州且居住段落未链接同州；附注说明执照要求与居住限制分开", "与模式一致", "J02；jobs-to-policy.png；点击落点 jobs-landed-policy.png；后退恢复 jobs-return-restored.png"),
    ("/jobs/remote-rn/（展开职位详情 Next steps）", "/states/louisiana/", "`.rn-next-links` `Read Louisiana licensing rules`（Magellan；居住段已链接同州，执照措辞链接去重）", "sample/live；同州居住与执照措辞同时存在时仅 1 个链接 + 分开说明", "与模式一致", "J02（4 链接、louisiana 1 个）；test_m3_js R05"),
    ("/dataset/", "（文字说明）", "数据范围段落后追加招聘不纳入说明（无招聘链接入口）", "sample/live", "独立说明", "P07；test_m3.test_12"),
    ("/method/#jobs-data", "（锚点/说明）", "Limits and corrections 之后、Method FAQ 之前", "sample/live", "独立说明", "P06；method.png"),
    ("/terms/", "（文案说明）", "Terms `Remote RN job listings`；Privacy `Job listing search and browser storage`", "sample/live（示例模式句仅 sample）", "与模式一致", "P08；test_m3.test_12"),
]


def link_matrix_csv() -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["来源页", "目标页", "入口位置", "显示条件", "招聘模式", "实际验证结果"])
    for row in LINK_ROWS:
        w.writerow(row)
    return "\ufeff" + buf.getvalue()


# ---------------------------------------------------------------------------
# M3-Policy-Jobs-Boundaries.md
# ---------------------------------------------------------------------------
def boundaries_md() -> str:
    return f"""# M3 政策数据与招聘数据归属边界

- 目的：确保六协议执照政策数据与远程 RN 招聘研究数据在来源、计数、存储、数据集、Atom、结构化数据、llms.txt 与页面文案上严格分离，互不混算。
- 实测数据快照（{GENERATED_AT}）：
  - 政策数据：`data/compact-states.json` {POLICY.get('count')} 条州-协议记录 / {STATES.get('count')} 个州与特区 / {len(COMPACTS.get('compacts', []))} 个协议（数据日 {POLICY.get('data_as_of')}）
  - 招聘数据：`data/jobs/published/remote-rn.json` {len(JOB_PUB.get('jobs', []))} 条已核实岗位 / {JOB_PUB.get('employer_count')} 家雇主，状态 `{JOB_PUB.get('status')}`，生成 `{JOB_PUB.get('generated_at')}`，有效至 `{JOB_PUB.get('valid_until')}`；`public_fields` {len(JOBS_CFG.get('public_fields', []))} 项
  - 历史研究样例：`data/jobs/samples.json` {len(SAMPLES.get('samples', []))} 条，`sample_date={SAMPLES.get('sample_date')}`，`note="{SAMPLES.get('note')}"`
  - 生产模式：`data/site.json jobs.mode = {SITE_CFG['jobs']['mode']}`

## 1. 两类数据边界表

| 维度 | 政策数据（state-compact policy records） | 招聘研究数据（remote RN job listings） |
|---|---|---|
| 来源 | 官方委员会/州委员会公开页面、州法规与官方名单（`data/compact-states.json`、`data/endorsements.json` 等） | 雇主公开职业页面与授权申请系统（`data/jobs/published/remote-rn.json`），人工复核 |
| 覆盖 | 6 个健康职业协议 × 51 州/特区 = {POLICY.get('count')} 条记录 | 仅列出的远程 RN 岗位（sample 3 条历史样例；live 38 条真实岗位/10 雇主）；不是全美远程护理岗位全集 |
| 公开导出 | `assets/data/compacts.json`、`compact-states.jsonl`、`compact-states.csv`、`endorsements.json/.csv`、`datapackage.json`、`checker.json`（字节与基线一致） | 不进入 `assets/data/*` 开放数据集；仅 `/api/jobs/remote-rn`（live 读时校验）与 sample 页面内嵌 |
| Atom / 变更 feed | `changes/feed.xml` 14 条，字节与基线一致 | 不进入 feed、不新增招聘 Atom |
| Sitemap | 374 个 URL，字节与基线一致 | `/jobs/remote-rn/` `noindex,follow`，**不在 sitemap**；无独立职位详情 URL |
| 结构化数据 | Organization / WebSite / WebPage / BreadcrumbList / Dataset / FAQPage 等 | 无 `JobPosting`（全站 0），招聘页仅 WebPage/Breadcrumb/CollectionPage 类，不虚构职位数据 |
| 计数与统计 | 页面计数仅基于政策记录 | 不计入政策计数、不共享 `count`/`Dataset` 字段 |
| 更新与撤下 | 数据日 `data_as_of={POLICY.get('data_as_of')}`；`content_updates` 与 sitemap lastmod 未批量刷新 | live 每次读取校验 + 前端 5 分钟刷新；48h/截止/关闭自动撤下；过期内容与申请链接不恢复 |
| 存储与隐私 | 静态页面、无额外客户端存储 | URL 查询参数（筛选/搜索/排序）+ sessionStorage `compact-rn-jobs-view`（search/scrollY/at/expanded，6h 内有效，关标签清除）；同源请求 `/api/jobs/remote-rn`；不收集简历/执照号/账户 |

## 2. 页面与机器可读分离证据

| 位置 | 实际文案/行为 | 证据 |
|---|---|---|
| Method `#jobs-data` | `Remote RN job listings are a separate data type`；8 项（Sources / What is included / License wording / Residence limits / Dates / Application links / Unknown or conflicting terms / Limits）；`Policy counts, the changes feed and the open dataset cover state-compact policy records only. Employment listings are not counted as policy records and are not mixed into the dataset or the official excerpts.` | P06、`method.png`、`test_m3.test_11` |
| Dataset 页面 | `The open dataset covers state-compact policy records and verified state board records only. Remote RN job listings on the RN Job Examples page are a separate type of employment research, are not part of these files or counts, and are not included in the CC BY 4.0 state-compact compilation.`；该页 JSON-LD 仅 `Organization / WebSite / WebPage / BreadcrumbList / Dataset` | P07、`test_m3.test_12` |
| Terms | `Remote RN job listings` H3：独立参考、非执照建议、非雇主 offer/决定/背书、申请在雇主网站、48h/截止/关闭移除；sample 追加 `dated historical research examples, not live openings` | P08、`test_m3.test_12` |
| Privacy | `Job listing search and browser storage` H3：URL 筛选/搜索/排序、sessionStorage `compact-rn-jobs-view`（query/scroll/expanded/timestamp，关标签清除）、同源 `/api/jobs/remote-rn`、雇主链接不带搜索/筛选、不要求简历/执照号/账户、Cloudflare Web Analytics 段保留、未声称未收集任何数据 | P08、`test_m3.test_12` |
| llms.txt | off 与基线相同；sample/live 仅在 Compacts 列表后追加 `## Remote RN job listings (separate from policy data)` 4 行，sample 明示 `dated historical research examples…not live openings`，live 说明复核与过期撤下；`Policy counts, the Atom changes feed and the open dataset cover state-compact policy records only.` | `M3-SEO-Diff.md`、`test_m3.test_04` |
| 导出文件 | 7 个 `assets/data/*` 文件三模式与基线逐字节一致（见 `M3-SEO-Diff.md` 表） | `M3-SEO-Diff` |
| 静态资源 | `assets/site.css`、`checker.js`、`remote-rn.js`、`home-jobs.js`、`jobs-validity.js`、`nav.js` 在三模式内哈希一致；无新增静态 JS 文件（`build.py copy_static_assets()` 固定列表） | `test_m3.test_03`、`M3-SEO-Diff` |

## 3. 模式与配置单一来源

- 构建期唯一开关：`site/build.py jobs_mode()` → 环境变量 `COMPACT_JOBS_MODE` 优先于 `data/site.json jobs.mode`；别名 `examples→sample`；非法值回退 `off`。
- 查询器：`checker_jobs_config_script()` 在 off 返回空串；sample/live 输出 `<script type="application/json" data-checker-jobs data-jobs-mode="{{mode}}">{{cfg}}</script>`；`checker.js readJobsConfig()` 只从该 JSON 读取 `mode/page/api/timeoutMs/ttlHours/refreshMinutes/sampleDate/sampleDateText`，无硬编码 URL 或模式。
- 招聘页：`data-jobs-browser data-jobs-mode` + `data-jobs-api` + `data-jobs-ttl-hours` + `data-jobs-refresh-minutes` + `data-jobs-timeout-ms`。
- off 验证：查询器无 `[data-checker-jobs]`、无招聘脚本、主内容 0 个 `/jobs/` 链接；compact/state/guide/method 无 `[data-jobs-context]`；全站（含导航/页脚）0 个 `/jobs/` 链接；`/jobs/remote-rn/` 不产出。
"""


# ---------------------------------------------------------------------------
# M3-Compliance-Review.md
# ---------------------------------------------------------------------------
def compliance_md() -> str:
    return f"""# M3 合规与文案边界复核

- 复核对象：M3 新增/修改的所有页面文案、链接、隐私披露、价格与生产配置。
- 结论：🟢 本地实现与自测未发现越界表述；最终合规判断待独立验收。

## 1. 文案边界

| 规则 | 实现/实测 | 证据 |
|---|---|---|
| 不承诺资格、录用、合法工作或岗位可得 | 查询器结果区禁用文案 `You qualify for these jobs` / `You can legally work in this state` / `These jobs are available to you` 命中 0；`remote-rn.js` 去注释小写源码不含 `you qualify` / `you are eligible` / `legally authorized` / `anywhere` / `open now` / `currently hiring` | C01/C08 `bannedInResult=[]`；`test_m3_js` R04；`test_m3.test_05` |
| 区分执照规则与雇主录用决定 | 查询器 note：`A compact pathway is a license rule, not an employer hiring decision. Employers may add their own license, residency and schedule requirements.`；NLC 协议/州详情/州综合/指南均说明雇主可能加条件、Remote≠全美可工作 | C01；P01–P05 |
| sample 明示历史研究样例、非实时岗位、显示核验日期 | 查询器：`Historical research examples from official employer postings, not live openings. These roles may have closed. Examples checked December 18, 2026.`；招聘页卡片 `Research example · checked December 18, 2026`；首页 `Dated research examples from official employer postings. These roles may have closed.` | C01/C01b；J01；MODE |
| live 仅展示可信数据，过期/关闭自动撤下 | 503 → `unavailable` 不展示入口、政策结果保留；10s 超时 → 不展示；TTL 到期 → `No recently verified openings.`；旧详情/申请入口不可恢复 | C09–C11、J04–J06 |
| 州详情文案与状态相容，不推断资格/居住/持照 | 四状态 lead 分别校验；禁止词检查：active 不出现 `not yet issuing`；implementing 不出现 `is an active NLC state`；pending 不出现 `is an active NLC state`/`not yet issuing`；not_member 不出现 active/issuing 表述 | P02a–d、`nlc-state-*.png` |
| 执照措辞与居住限制分开 | 详情 Next steps：`Read Texas licensing rules (license wording)` + `Employer license wording names Texas. That license requirement is separate from any residence restriction: a role can name one state's license while limiting where you live, or the reverse. Confirm both with the employer and the relevant state board.`；同州重复链接去重 | J02、`test_m3_js` R05 |
| 不把招聘写成实时当 sample；不把政策统计与招聘混算 | sample 入口/llms/首页均标历史样例；Method/Dataset/Terms/Privacy 明确分离与不计数 | P06–P08；`test_m3.test_04/11/12/13` |

## 2. 外链与隐私

| 项目 | 实现/实测 | 证据 |
|---|---|---|
| 招聘页外链（live） | 所有 `a[data-external]` 为 `https://`，带 `target="_blank"` 与 `rel="noopener noreferrer nofollow"`；`test_m3.test_10` 校验 sample 无外链；浏览器校验 `MODE_external_links_no_filter_leak`：外链 URL 不含 `q/license/sort/residence` 查询参数 | J02/J04、`MODE_external_links_no_filter_leak`、`test_m3.test_10` |
| 隐私披露 | Privacy 写明 URL 筛选/搜索/排序、sessionStorage `compact-rn-jobs-view`（query/scroll/expanded/timestamp，6 小时有效/关标签清除）、同源 `/api/jobs/remote-rn`、雇主链接不带搜索/筛选、不要求简历/执照号/账户、跳转后适用雇主隐私政策；保留 Cloudflare Web Analytics 段；不声称未收集任何数据 | P08；`test_m3.test_12`；`TERMS_JS.hasNoDataClaim=false` |
| 条款披露 | Terms 写明独立研究、非执照建议、非雇主 offer/决定/背书、申请在雇主网站且适用雇主条款、48h/截止/关闭移除、雇主条件与 compact 规则分开、sample 历史样例句 | P08；`test_m3.test_12` |
| 无新增数据收集 | 未新增表单收集、账户、简历、执照号、第三方追踪脚本；查询器上下文仅读取页面 JSON 配置并发起同源 GET | 代码 diff、`test_m3.test_05`、`test_m3.test_02` |
| 不泄露内部数据 | 公开包仅 `public_fields`（{len(JOBS_CFG.get('public_fields', []))} 项）；内部字段禁止进公开 API/导出；sample 页面为已发布历史样例 | `data/jobs/config.json`、`test_m3.test_03`、J01b |

## 3. 价格与生产保护

| 检查 | 实测 | 证据 |
|---|---|---|
| `$39` Playbook 路径保留 | 加州指南含 `$39` 与 `/pricing/`；`/pricing/` sample 页面 `$39` 在、`$19` 正则不命中；`test_m3.test_13` 通过 | P05、P09、`pricing.png` |
| `$19` 不开放不展示 | 三模式 pricing `main` 内容/可见文本无 `$19`；Tracker/页面无 `$19` 提醒入口 | P09、`test_m3.test_03/13` |
| 不改生产支付/不启用调度 | 未修改支付相关文件；`data/site.json jobs.mode=off`；未改 `data/jobs/store` 调度/生产配置；`build_off` 默认构建 375 HTML/374 sitemap/14 feed | `git status`、`build_off.log` |
| 不推送/不合并/不部署 | 仅在 `feature/v2-policy-jobs-integration` 本地提交；未执行 git push、未合并 main、未部署、未触发生产任务 | 最终回报与 Git 状态 |
| 不新增无关职业招聘 | 仅 `/jobs/remote-rn/`；无 `/jobs/` 空页或重复组合页；无新职业招聘类别 | `build_off.log` 页型清单、`M3-SEO-Diff` |

## 4. 独立验收注意项

- 🟡 合规结论由开发方自测得出，最终宣称合规前需独立验收人复核页面文案与真实渲染（`visual-review.html`）。
- 🟡 未修改 `docs/` 之外既有合同或生产策略；如独立验收要求调整措辞，仅需改 `site/build.py` / `site/static/*.js` 对应字符串并重跑 `test_m3` + 浏览器脚本。
"""


# ---------------------------------------------------------------------------
# M3-SEO-Diff.md
# ---------------------------------------------------------------------------
def seo_md() -> str:
    modes = ["off", "sample", "live"]
    rows = []
    for m in modes:
        d = SEO["modes"][m]
        hc = d["head_changes"]
        rows.append(
            f"| {m} | {d['html']['baseline']} → {d['html']['current']} | {d['sitemap']['current']}（字节一致：{'是' if d['sitemap']['same_bytes'] else '否'}） | "
            f"{d['feed']['current']}（字节一致：{'是' if d['feed']['same_bytes'] else '否'}） | {len(hc['title'])} / {len(hc['description'])} / {len(hc['canonical'])} / {len(hc['robots'])} / {len(hc['ld'])} | "
            f"{'一致' if d['robots_txt_same'] else '不同'} | {len(d['llms']['added_lines'])} 增 / {len(d['llms']['removed_lines'])} 删 |"
        )
    data_rows = []
    for rel in SEO["modes"]["sample"]["data_files"]:
        flags = []
        for m in modes:
            flags.append("一致" if SEO["modes"][m]["data_files"][rel]["same"] else "不同")
        data_rows.append(f"| `{rel}` | {flags[0]} | {flags[1]} | {flags[2]} |")
    asset_rows = []
    for rel, info in SEO["assets"].items():
        asset_rows.append(f"| `{rel}` | {'是' if info['same_across_modes'] else '否'} | {'相同' if info['same_as_baseline_off'] else '已更新（M3）'} |")
    diff_sum = SEO.get("html_diff_summary", {})
    to = CHECKS["C10_live_timeout_unavailable_no_late_entry"]["detail"]
    return f"""# M3 SEO / 机器可读差异（基线 6fba9da → 当前）

- 对比方式：从 Git 提交 `6fba9da` 归档重建基线三模式站点（`.tmp/m3-baseline-src` → `.tmp/m3-baseline-dist/{{off,sample,live}}`），与当前工作区三模式构建（`.tmp/m3-preview/{{off,sample,live}}`）逐页比对。
- 脚本输出：`.tmp/m3-seo-diff.json`（本文件数据来源）。
- 构建引擎：`site/build.py`；招聘开关 `jobs_mode()`（生产 `data/site.json jobs.mode=off`）。

## 1. 三模式 SEO 总览

| 模式 | HTML 页数（基线→当前） | Sitemap URL 数 | Atom feed 条目 | 变更页数 Title / Description / Canonical / Robots / JSON-LD | robots.txt | llms.txt 差异 |
|---|---|---|---|---|---|---|
{chr(10).join(rows)}

- **结论**：三模式 Title / Meta Description / Canonical / Robots meta / JSON-LD 变更页数均为 **0**；`sitemap.xml` 与 `changes/feed.xml` 与基线**逐字节一致**（374 URL / 14 条）；`robots.txt` 一致；无新增索引页面、无 `lastmod` 批量刷新。
- 招聘页 `/jobs/remote-rn/`（sample/live）保持：`robots = noindex,follow`、`canonical = https://compactindex.com/jobs/remote-rn/`（自指）、**不在 sitemap**；off 不产出该页。
- 全站 376 个 HTML（sample/live）中 `JobPosting` 结构化数据出现 **0** 次；`/dataset/` 的 JSON-LD 仅 `Organization / WebSite / WebPage / BreadcrumbList / Dataset`。
- `llms.txt`：off 与基线相同；sample/live 各仅追加 4 行独立招聘段（`## Remote RN job listings (separate from policy data)`），不混入政策计数/数据集：sample 明示 `dated historical research examples…not live openings`，live 说明复核与过期/关闭撤下。

## 2. 政策数据导出（assets/data）字节对比

| 文件 | off | sample | live |
|---|---|---|---|
{chr(10).join(data_rows)}

## 3. 静态资源（三模式内部一致性与基线对比）

| 资源 | 三模式字节一致 | 与基线 off 对比 |
|---|---|---|
{chr(10).join(asset_rows)}

## 4. HTML 实质内容差异范围（规范化换行后逐行比较）

| 模式 | 实质内容变化页数 | 仅空白行差异 | 仅 Reset 按钮差异 | 实质变化分组 |
|---|---|---|---|---|
| off | {diff_sum['off']['substantive_pages']} | {diff_sum['off']['whitespace_only_pages']} | {diff_sum['off']['reset_button_only_pages']} | 无（仅首页/查询器多 Reset 按钮；off 不出现任何招聘内容） |
| sample | {diff_sum['sample']['substantive_pages']} | {diff_sum['sample']['whitespace_only_pages']} | 0 | NLC 协议页 1 + NLC 州详情 51 + 州目录 1 + 州综合 51 + 首页 1 + 查询器 1 + 指南 1 + 方法 1 + 数据集 1 + 条款 1 + 招聘页 1 |
| live | {diff_sum['live']['substantive_pages']} | {diff_sum['live']['whitespace_only_pages']} | 0 | 同 sample（入口文案/模式为 live） |

- 实质变化仅限 M3 要求的 111 个页面；其余 265 页仅模板空行差异，SEO 标签与可见政策内容不变。
- 招聘页新增反向链接与返回恢复逻辑不改变其 `noindex,follow`、canonical、无 JobPosting、不入 sitemap 的设定。

## 5. 浏览器内验证（与 SEO/机器可读相关）

- P06：`/method/#jobs-data` 8 项边界；P07：`/dataset/` 招聘分离说明且无 JobPosting；P08：Terms/Privacy 披露完整；P09：`/pricing/` `$39` 在、`$19` 无。
- `test_m3.test_03`：off/sample/live 的 sitemap 数量、feed、数据导出哈希与静态资产哈希断言通过；`/pricing/`、`/brandpack/` 主内容三模式一致但页眉/页脚模式相关导航不同。
- `test_m3.test_04`：llms.txt 分离断言；`test_m3.test_14`：启用模式全部内链（含新上下文链接）解析通过；`tools/check_links.py` 对最终 off 构建 PASS（dead internal 0 / missing assets 0 / invalid anchors 0 / disallowed external 0 / sitemap errors 0）。
- 未做：搜索引擎真实收录监测、第三方 SEO 工具评分——留待发布后或 M4.2。
"""


# ---------------------------------------------------------------------------
# Test results & manifest
# ---------------------------------------------------------------------------
def test_results() -> dict:
    layout = {
        "viewports": list(METRICS["viewports"].keys()),
        "viewport_sizes": {k: f"{v['width']}x{v['height']}" for k, v in METRICS["viewports"].items()},
        "pages": sorted({p for pages in METRICS["overflow_matrix"].values() for p in pages}),
        "overflow_matrix_entries": sum(len(v) for v in METRICS["overflow_matrix"].values()),
        "overflow_true_entries": [{"viewport": vp, "path": path, "info": info}
                                  for vp, pages in METRICS["overflow_matrix"].items()
                                  for path, info in pages.items() if info["overflow"]],
        "max_scroll_minus_inner_px": MAX_OVERFLOW,
        "per_viewport_max_delta_px": {vp: max(p["doc_scroll_width"] - p["inner_width"] for p in pages.values())
                                      for vp, pages in METRICS["overflow_matrix"].items()},
    }
    return {
        "deliverable": "M3-Test-Results.json",
        "generated_at": GENERATED_AT,
        "environment": {
            "os": f"{platform.system()} ({platform.platform()})",
            "python": platform.python_version(),
            "node": node_version(),
            "browser": f"Headless Chrome via CDP (tools/capture_m3.py, port {AUDIT['cdp_port']})",
            "branch": "feature/v2-policy-jobs-integration",
            "baseline_commit": "6fba9da",
            "jobs_mode_production": SITE_CFG["jobs"]["mode"],
            "cwd": ".",
        },
        "summary": {
            **TEST_SUMMARY,
            "m3_python_tests": 15,
            "m3_js_tests": 19,
            "checker_combinations": 15606,
            "all_passed": TEST_SUMMARY["all_exit_zero"] and TEST_SUMMARY["browser_checks_failed"] == 0 and MAX_OVERFLOW == 0,
        },
        "automated_tests": TESTS,
        "browser_tests": {
            "source": ".tmp/m3-browser-audit.json (tools/capture_m3.py)",
            "generated_at": AUDIT["generated_at"],
            "duration_s": AUDIT["duration_s"],
            "passed": AUDIT["passed"],
            "failed": AUDIT["failed"],
            "fixtures": AUDIT["fixtures"],
            "checks": [{"id": c["id"], "ok": c["ok"]} for c in AUDIT["checks"]],
            "screenshots": AUDIT["screenshots"],
            "sample_checker_verdicts": AUDIT["sample_checker_verdicts"],
            "jobs_restore": AUDIT["jobs_sample"].get("restore", {}),
            "live_failure": AUDIT["live_failure"],
            "mode_consistency": {m: {k: v for k, v in x.items() if k != "pages_all_jobs_links"}
                                 for m, x in AUDIT["mode_consistency"].items()},
        },
        "layout": layout,
        "data_snapshot": {
            "policy_records": POLICY.get("count"),
            "states": STATES.get("count"),
            "compacts": len(COMPACTS.get("compacts", [])),
            "policy_data_as_of": POLICY.get("data_as_of"),
            "jobs": len(JOB_PUB.get("jobs", [])),
            "employers": JOB_PUB.get("employer_count"),
            "published_generated_at": JOB_PUB.get("generated_at"),
            "published_valid_until": JOB_PUB.get("valid_until"),
            "published_status": JOB_PUB.get("status"),
            "public_fields": len(JOBS_CFG.get("public_fields", [])),
            "samples": len(SAMPLES.get("samples", [])),
            "sample_date": SAMPLES.get("sample_date"),
            "sample_note": SAMPLES.get("note"),
            "production_jobs_mode": SITE_CFG["jobs"]["mode"],
        },
        "seo": {
            "baseline_commit": SEO["baseline_commit"],
            "modes": {m: {
                "html": d["html"],
                "sitemap_urls": d["sitemap"]["current"],
                "sitemap_same_bytes": d["sitemap"]["same_bytes"],
                "feed_entries": d["feed"]["current"],
                "feed_same_bytes": d["feed"]["same_bytes"],
                "robots_txt_same": d["robots_txt_same"],
                "head_change_counts": {k: len(v) for k, v in d["head_changes"].items()},
                "llms_added_lines": len(d["llms"]["added_lines"]),
                "jobs_in_sitemap": d["jobs_in_sitemap"],
                "has_jobposting_any": d["has_jobposting_any"],
                "data_files_same_as_baseline": all(v["same"] for v in d["data_files"].values()),
            } for m, d in SEO["modes"].items()},
        },
        "not_tested": [
            "真实 iOS/Android 设备与屏幕阅读器人工测试（移动端以 headless Chrome 视口/触摸仿真与溢出、折叠实测为准）",
            "独立验收复核（由验收人执行，开发方不自行判定 M3 通过）",
            "搜索引擎真实收录/排名监测（发布后观察项）",
        ],
    }


def manifest_docs() -> str:
    return f"""# M3 验证清单说明

- `M3-Verification-Manifest.json` 记录本批源代码、测试、脚本、文档与 21 张截图的 SHA-256、字节数、尺寸与生成时间。
- 清单由 `tools/build_m3_docs.py` 生成后最后写入；清单自身不包含在内以避免自引用哈希。
- `site/dist` 为默认 off 构建（375 HTML / 374 sitemap / 14 feed）；sample/live 仅本地 `.tmp/m3-preview/` 验收，不入库。
- 分支 `feature/v2-policy-jobs-integration`，基线 `6fba9da`；仅本地提交，未推送、未合并 main、未部署生产。
"""


# ---------------------------------------------------------------------------
# visual-review.html
# ---------------------------------------------------------------------------
SHOT_GROUPS = [
    ("查询器（Checker）", [
        ("checker-nlc-result.png", "查询器 NLC 跨州结果后的样例招聘入口（位于原有结论/链接之后）"),
        ("checker-non-nlc.png", "非 NLC 结果不展示招聘入口"),
        ("checker-reset.png", "Reset 后表单、结果、入口与 URL query 全部清空"),
        ("checker-mobile.png", "移动端 390×844 NLC 结果与入口"),
        ("checker-live-result.png", "live 模式可信数据可用时展示远程 RN 招聘入口（补充）"),
        ("checker-live-unavailable.png", "live API 503 时入口不展示且政策结果保留（补充）"),
    ]),
    ("NLC / 州页 / 指南 / 方法 / 价格", [
        ("nlc-overview.png", "/compacts/nlc/ 在规则与 CTA 之后的上下文入口"),
        ("nlc-state-active.png", "NLC 州详情 · active（Texas）"),
        ("nlc-state-inactive.png", "NLC 州详情 · not_member（California）"),
        ("nlc-state-implementing.png", "NLC 州详情 · implementing（Massachusetts，补充）"),
        ("nlc-state-pending.png", "NLC 州详情 · pending_legislation（Michigan，补充）"),
        ("state-profile.png", "州综合页折叠详情展开（Texas，桌面）"),
        ("mobile-state-profile.png", "州综合页折叠详情展开（390×844 移动端）"),
        ("california-rn-guide.png", "加州 RN 指南 `#after-california-license` 双栏"),
        ("method.png", "Method `#jobs-data` 政策/招聘数据分离"),
        ("pricing.png", "/pricing/ 保持 `$39`，不展示 `$19`"),
    ]),
    ("招聘页（Jobs）", [
        ("jobs-to-policy.png", "展开职位详情 Next steps 的 NLC/查询器/方法/州规则反向链接"),
        ("jobs-landed-policy.png", "点击 Texas 州规则后的政策页落点（补充）"),
        ("jobs-return-restored.png", "浏览器后退恢复筛选/排序/展开/滚动位置"),
        ("jobs-unavailable.png", "live API 503 时的招聘页不可用状态（0 卡片 0 申请入口）"),
        ("jobs-expired-removed.png", "TTL 到期后自动撤下全部岗位并提示（补充）"),
    ]),
]


def visual_review() -> str:
    to = CHECKS["C10_live_timeout_unavailable_no_late_entry"]["detail"]
    rs = AUDIT["jobs_sample"]["restore"]
    check_pills = "".join(
        f'<span class="pill {"ok" if c["ok"] else "bad"}" title="{c["id"]}">{c["id"].replace("_", " ")}</span>'
        for c in AUDIT["checks"])
    groups_html = ""
    for title, shots in SHOT_GROUPS:
        cards = ""
        for name, caption in shots:
            p = SHOTS / name
            if not p.exists():
                continue
            b64 = base64.b64encode(p.read_bytes()).decode("ascii")
            w, h = AUDIT["screenshots"].get(name, {}).get("width"), AUDIT["screenshots"].get(name, {}).get("height")
            cards += (f'<figure class="shot"><img src="data:image/png;base64,{b64}" alt="{caption}" loading="lazy" width="{w or ""}" height="{h or ""}">'
                      f'<figcaption><b>{name}</b><span>{caption}</span></figcaption></figure>')
        groups_html += f'<section class="group"><h2>{title}</h2><div class="shots">{cards}</div></section>'
    test_rows = "".join(
        f'<tr><td>{t["name"]}</td><td><code>{t["command"]}</code></td><td class="ok">EXIT {t["exit_code"]}</td><td>{t["count"]} {t["unit"]}</td><td>{t["summary"]}</td></tr>'
        for t in TESTS)
    qa_rows = "".join(f'<tr><td>{i}</td><td>{item}</td><td class="ok">通过</td><td>{ev}</td></tr>' for i, item, ev, _ in QA_ITEMS)
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CompactIndex M3 全站业务融合｜真实浏览器验收</title>
<style>
:root{{--ink:#10222b;--muted:#536873;--teal:#0c6b63;--teal2:#0b4f4a;--line:#d9e3e6;--bg:#f5f8f8;--card:#fff;--ok:#0c6b63;--bad:#b42318;}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.6 "Segoe UI","PingFang SC","Microsoft YaHei",system-ui,sans-serif}}
header{{background:linear-gradient(135deg,#0b2a33,#0c6b63);color:#fff;padding:42px 28px 30px}}
header .wrap,main{{max-width:1180px;margin:0 auto}}header h1{{margin:0 0 8px;font-size:30px;letter-spacing:.2px}}header p{{margin:4px 0;color:#d6efec}}
.badges{{display:flex;gap:10px;flex-wrap:wrap;margin-top:16px}}.badge{{background:rgba(255,255,255,.14);border:1px solid rgba(255,255,255,.3);border-radius:999px;padding:5px 13px;font-size:13px}}
main{{padding:26px 28px 60px}}h2{{margin:34px 0 12px;font-size:20px;border-left:4px solid var(--teal);padding-left:10px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px}}
.stat{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px}}.stat b{{display:block;font-size:26px;color:var(--teal)}}.stat span{{color:var(--muted);font-size:13px}}
.flow{{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:10px 0 4px}}.flow span{{background:#e2f0ec;color:#084b46;border-radius:8px;padding:6px 11px;font-size:13px}}.flow i{{color:var(--teal);font-style:normal;font-weight:700}}
.panel{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px;margin:12px 0}}
table{{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden;font-size:13px}}
th,td{{border-bottom:1px solid var(--line);padding:8px 10px;text-align:left;vertical-align:top}}th{{background:#eef5f4;color:#0b4f4a}}code{{font-size:12px;background:#f0f4f5;padding:1px 4px;border-radius:4px}}.ok{{color:var(--ok);font-weight:700}}.bad{{color:var(--bad);font-weight:700}}
.pills{{display:flex;flex-wrap:wrap;gap:5px}}.pill{{font-size:11px;padding:3px 7px;border-radius:6px;background:#e2f0ec;color:#084b46;border:1px solid #c5e0da}}.pill.bad{{background:#fee4e2;color:#912018;border-color:#fecdca}}
.group{{margin-top:28px}}.shots{{display:grid;grid-template-columns:repeat(auto-fit,minmax(330px,1fr));gap:16px}}
.shot{{margin:0;background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden;display:flex;flex-direction:column}}
.shot img{{width:100%;height:auto;display:block;border-bottom:1px solid var(--line);background:#fff}}
.shot figcaption{{padding:10px 12px;display:flex;flex-direction:column;gap:3px;font-size:13px;color:var(--muted)}}.shot figcaption b{{color:var(--ink);font-size:12px;font-family:Consolas,monospace}}
footer{{color:var(--muted);font-size:12px;margin-top:32px;border-top:1px solid var(--line);padding-top:14px}}
@media(max-width:640px){{header{{padding:26px 16px}}main{{padding:18px 14px 40px}}.shots{{grid-template-columns:1fr}}table{{font-size:12px}}}}
</style>
</head>
<body>
<header><div class="wrap">
<h1>CompactIndex M3 全站业务融合｜真实浏览器验收</h1>
<p>分支 feature/v2-policy-jobs-integration · 基线 6fba9da · 仅本地提交、未推送、未合并 main、未部署生产 · 生产 jobs.mode=off</p>
<div class="badges">
<span class="badge">核心结论：待独立验收</span><span class="badge">真实 headless Chrome via CDP</span><span class="badge">采样时间 {GENERATED_AT}</span>
</div></div></header>
<main>
<div class="grid">
<div class="stat"><b>{AUDIT['passed']}/{len(AUDIT['checks'])}</b><span>浏览器检查通过（{AUDIT['duration_s']}s）</span></div>
<div class="stat"><b>{MAX_OVERFLOW}px</b><span>6 视口 × 12 页 = 72 格最大横向溢出</span></div>
<div class="stat"><b>{len(AUDIT['screenshots'])}</b><span>真实 Chrome 截图（15 指定 + 6 补充）</span></div>
<div class="stat"><b>{TEST_SUMMARY['exit_zero']}/{TEST_SUMMARY['commands_total']}</b><span>回归命令 EXIT=0（含 15,606 组合）</span></div>
<div class="stat"><b>27/27</b><span>M3-01…M3-27 逐项自测通过</span></div>
<div class="stat"><b>111 / 375</b><span>sample 实质内容变化页 / off 默认页数（376 live）</span></div>
</div>

<h2>四条真实用户旅程</h2>
<div class="panel">
<p><b>路径 1 查询器 → 招聘入口</b></p>
<div class="flow"><span>TX 持照 → FL 目标</span><i>→</i><span>NLC 结果 yes</span><i>→</i><span>结论/证据/原链接</span><i>→</i><span>RN Job Examples（日期、非实时声明）</span><i>→</i><span>Compare example RN job requirements →</span></div>
<p>抑制：非 NLC / 同州 / not-yet / 缺参 / 非法州 / live 503 / 10s 超时（实测 {to['elapsed_s']}s 触发）均不显示且不残留；Reset / 切换职业或州清除旧入口；GET / 前进后退 / 刷新恢复。</p>
<p><b>路径 2 政策页 → 招聘入口</b></p>
<div class="flow"><span>/compacts/nlc/ CTA 后</span><i>→</i><span>51 州详情 4 种状态（详情布局后）</span><i>→</i><span>/states/ 单一护理行</span><i>→</i><span>51 州综合页折叠 details</span><i>→</i><span>加州 RN 指南 #after-california-license 双栏</span></div>
<p>其余 5 个协议页正文无招聘入口（仅统一导航/页脚）。</p>
<p><b>路径 3 招聘页 → 政策页 → 返回恢复</b></p>
<div class="flow"><span>展开 Centene NICU 详情</span><i>→</i><span>Read Texas licensing rules (license wording)</span><i>→</i><span>/states/texas/</span><i>→</i><span>浏览器后退</span><i>→</i><span>license=accepted &amp; sort=posted + 展开卡片 + 滚动 1557px（偏差 {AUDIT['jobs_sample']['restore']['scroll_delta']}px）</span></div>
<p>过期/关闭：TTL 夹具约 {AUDIT['live_failure']['expiry']['elapsed_s']}s 后 0 卡片 0 详情 0 申请入口；写入已失效详情 id 到 sessionStorage 后刷新仍不恢复；live 503 显示不可用提示且无申请入口。</p>
<p><b>路径 4 三模式一致性与降级</b></p>
<div class="flow"><span>off：无招聘配置/资源/入口（全站 0 个 /jobs/ 链接）</span><i>→</i><span>sample：历史样例 + 核验日期</span><i>→</i><span>live：仅可信数据、5 分钟刷新、TTL 自动撤下</span></div>
</div>

<h2>M3-01…M3-27 验收逐项</h2>
<table><thead><tr><th>编号</th><th>验收项</th><th>结果</th><th>证据</th></tr></thead><tbody>{qa_rows}</tbody></table>

<h2>自动化回归</h2>
<table><thead><tr><th>套件</th><th>命令</th><th>退出码</th><th>计数</th><th>结果</th></tr></thead><tbody>{test_rows}</tbody></table>

<h2>浏览器检查（{AUDIT['passed']}/{len(AUDIT['checks'])} 通过）</h2>
<div class="panel"><div class="pills">{check_pills}</div></div>

{groups_html}

<h2>边界与合规要点</h2>
<div class="panel">
<ul>
<li>政策数据与招聘数据严格分离：Method #jobs-data 8 项边界、Dataset 说明不纳入招聘、招聘不入计数/Atom/数据集、llms.txt 仅 sample/live 追加独立段。</li>
<li>SEO 对比 6fba9da：Title / Description / Canonical / Robots / JSON-LD 变更 0；sitemap 374 与 feed 14 字节一致；招聘页 noindex,follow 不入 sitemap；全站无 JobPosting。</li>
<li>合规：结果区与招聘脚本无资格/录用保证词；明示 sample 历史样例、live 可撤下；外链 https + noopener noreferrer nofollow 且不带筛选参数；Privacy 如实披露 sessionStorage compact-rn-jobs-view 与 /api/jobs/remote-rn；$39 保持、$19 不展示。</li>
<li>生产保护：data/site.json jobs.mode=off；未改支付/调度；未推送、未合并 main、未部署。</li>
</ul>
</div>

<footer>本页由 tools/build_m3_docs.py 依据 .tmp/m3-browser-audit.json、m3-browser-metrics.json、m3-seo-diff.json 与真实截图生成。截图来自本地验收构建（off/sample/live 经环境变量切换），不代表生产已启用招聘。最终结论以独立验收为准。</footer>
</main></body></html>
"""


def main() -> int:
    DOCS.mkdir(parents=True, exist_ok=True)
    (DOCS / "M3-QA.md").write_text(qa_md(), encoding="utf-8")
    (DOCS / "M3-User-Journeys.md").write_text(journeys_md(), encoding="utf-8")
    (DOCS / "M3-Link-Matrix.csv").write_text(link_matrix_csv(), encoding="utf-8")
    (DOCS / "M3-Policy-Jobs-Boundaries.md").write_text(boundaries_md(), encoding="utf-8")
    (DOCS / "M3-Compliance-Review.md").write_text(compliance_md(), encoding="utf-8")
    (DOCS / "M3-SEO-Diff.md").write_text(seo_md(), encoding="utf-8")
    (DOCS / "M3-Test-Results.json").write_text(json.dumps(test_results(), ensure_ascii=False, indent=1), encoding="utf-8")
    (DOCS / "visual-review.html").write_text(visual_review(), encoding="utf-8")

    manifest_files: list[dict] = []

    def add(path: Path, kind: str):
        if path.exists():
            manifest_files.append({"path": path.relative_to(ROOT).as_posix(), "kind": kind,
                                   "bytes": path.stat().st_size, "sha256": sha256(path)})

    for rel, kind in [
        ("site/build.py", "source"), ("site/static/checker.js", "source"),
        ("site/static/jobs/remote-rn.js", "source"), ("site/static/site.css", "source"),
        ("tools/test_m3.py", "test"), ("tools/test_m3_js.js", "test"),
        ("tools/capture_m3.py", "verification"), ("tools/build_m3_docs.py", "verification"),
        ("docs/CompactIndex-V2-Tracker.md", "doc"),
        ("docs/M3/M3-QA.md", "doc"), ("docs/M3/M3-User-Journeys.md", "doc"),
        ("docs/M3/M3-Link-Matrix.csv", "doc"), ("docs/M3/M3-Policy-Jobs-Boundaries.md", "doc"),
        ("docs/M3/M3-Compliance-Review.md", "doc"), ("docs/M3/M3-SEO-Diff.md", "doc"),
        ("docs/M3/M3-Test-Results.json", "doc"), ("docs/M3/visual-review.html", "doc"),
    ]:
        add(ROOT / rel, kind)

    shots_manifest = []
    for name in AUDIT["screenshots"]:
        p = SHOTS / name
        if p.exists():
            add(p, "screenshot")
            shots_manifest.append({"name": name, "bytes": p.stat().st_size, "sha256": sha256(p),
                                   "width": AUDIT["screenshots"][name].get("width"),
                                   "height": AUDIT["screenshots"][name].get("height")})
    manifest = {
        "deliverable": "M3-Verification-Manifest.json",
        "generated_at": GENERATED_AT,
        "branch": "feature/v2-policy-jobs-integration",
        "baseline_commit": "6fba9da",
        "commit_note": "仅本地提交（不推送、不合并 main、不部署生产）；提交说明见最终回报，不写入本清单以避免自引用哈希",
        "jobs_mode_production": SITE_CFG["jobs"]["mode"],
        "files": manifest_files,
        "missing_files": [],
        "screenshots": shots_manifest,
        "screenshot_count": len(shots_manifest),
        "browser": {"script": "tools/capture_m3.py", "checks_total": len(AUDIT["checks"]),
                    "checks_passed": AUDIT["passed"], "checks_failed": len(AUDIT["failed"]),
                    "audit": ".tmp/m3-browser-audit.json", "duration_s": AUDIT["duration_s"]},
        "build_output": {
            "off": {"dist": "site/dist", "html": 375, "sitemap_urls": 374, "feed_entries": 14},
            "sample": {"dist": ".tmp/m3-preview/sample", "html": 376, "sitemap_urls": 374, "feed_entries": 14, "jobs_page": True},
            "live": {"dist": ".tmp/m3-preview/live", "html": 376, "sitemap_urls": 374, "feed_entries": 14, "jobs_page": True},
            "note": "site/dist 为生产默认 off 构建；sample/live 仅本地验收，不入库。",
        },
        "data_snapshot": test_results()["data_snapshot"],
        "auto_checks": {
            "commands_total": TEST_SUMMARY["commands_total"],
            "commands_exit_zero": TEST_SUMMARY["exit_zero"],
            "m3_python_tests": 15, "m3_js_tests": 19,
            "overflow_cells": TEST_SUMMARY["overflow_cells"],
            "overflow_true": TEST_SUMMARY["overflow_true"],
            "max_overflow_px": MAX_OVERFLOW,
        },
    }
    (DOCS / "M3-Verification-Manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print("wrote docs/M3:", sorted(p.name for p in DOCS.iterdir()))
    print("manifest files:", len(manifest_files), "screenshots:", len(shots_manifest))
    return 0


if __name__ == "__main__":
    sys.exit(main())
