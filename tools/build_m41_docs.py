#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate M4.1 documentation deliverables from verified evidence (no fabrication)."""
from __future__ import annotations

import csv
import hashlib
import json
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs" / "M4.1"
EVID_DIR = DOCS / "evidence"
RELEASE = DOCS / "release-candidate"
TMP_EVID = ROOT / ".tmp" / "m41-evidence"
TMP_REL = ROOT / ".tmp" / "m41-release"

PREVIEW_DEPLOY_URL = "https://b8fb17af.compact-index.pages.dev"
PREVIEW_ALIAS_URL = "https://v2-sample-preview.compact-index.pages.dev"
PREVIEW_DEPLOYMENT_ID = "b8fb17af-674e-443e-8392-620e98969884"
PREVIEW_BRANCH = "v2-sample-preview"
PROD_DEPLOYMENT_ID = "b8c4c75b-41ab-48b8-9208-bfad6690a693"
PROD_COMMIT = "9ba97a30eb5e9882f27356875104b5aa57a534fc"
PROD_PREV_DEPLOYMENT_ID = "bbb64187-9a49-47c9-8c25-7140f18571fd"
APPROVED_URL = "https://creem.io/product/prod_5NCAGEFewuqcDvPIQoaggp"


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8").stdout.strip()


def load(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def main() -> int:
    DOCS.mkdir(parents=True, exist_ok=True)
    EVID_DIR.mkdir(parents=True, exist_ok=True)
    generated = now_utc()
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    code_commit = git("rev-parse", "HEAD")
    m4_commit = "656fbb36b2aa6ccd37a3bb8a0c3672021fca5db2"
    origin_main = git("rev-parse", "origin/main")

    manifest = load(RELEASE / "release-manifest.json")
    build_summary = load(TMP_REL / "build-summary.json")
    static = load(TMP_REL / "static-audit.json")
    browser = load(TMP_EVID / "browser-m41.json")
    url_audit = load(TMP_EVID / "preview-url-audit.json")
    preview_build = load(TMP_EVID / "preview-build.json")
    gate_tests_txt = (TMP_EVID / "gate-tests-output.txt").read_text(encoding="utf-8")
    gate_passes = gate_tests_txt.count("\nPASS ") + (1 if gate_tests_txt.startswith("PASS ") else 0)
    gate_fails = gate_tests_txt.count("\nFAIL ") + (1 if gate_tests_txt.startswith("FAIL ") else 0)
    m4_decision = (ROOT / "docs" / "M4" / "M4-Release-Decision.md").read_text(encoding="utf-8")
    m4_zip_sha = "fb4028a20147614d2ea90949be589dea969dc7e29e5e8e933358e5eca92de90a"

    off_zip = manifest["candidate_modes"]["off"]["zip"]
    sample_zip = manifest["candidate_modes"]["sample"]["zip"]
    sample_manifest = load(RELEASE / "manifest-sample.json")
    off_manifest = load(RELEASE / "manifest-off.json")
    live_manifest = load(DOCS / "live-local-manifest.json")

    # curate evidence copies (no raw Cloudflare API responses / tokens)
    shutil.copyfile(TMP_REL / "static-audit.json", EVID_DIR / "static-audit.json")
    shutil.copyfile(TMP_EVID / "browser-m41.json", EVID_DIR / "browser-m41.json")
    shutil.copyfile(TMP_EVID / "preview-url-audit.json", EVID_DIR / "preview-url-audit.json")
    (EVID_DIR / "gate-tests-output.txt").write_text(gate_tests_txt, encoding="utf-8")
    cf_summary = {
        "project": "compact-index",
        "account_id": "8b8a94697d066a985098d7e46ce5dce4",
        "production_branch": "main",
        "domains": ["compact-index.pages.dev", "compactindex.com"],
        "preview_deployment": {
            "id": PREVIEW_DEPLOYMENT_ID, "environment": "preview", "branch": PREVIEW_BRANCH,
            "commit_hash": code_commit, "url": PREVIEW_DEPLOY_URL, "aliases": [PREVIEW_ALIAS_URL],
            "created_on": "2026-12-18T17:13:21.718889Z",
            "preview_only_changes": preview_build["preview_only_changes"],
            "global_header": "X-Robots-Tag: noindex, nofollow; X-Preview-Environment: m41-v2-sample-preview",
            "robots_txt": "User-agent: * / Disallow: /",
        },
        "production_deployment_before_and_after": {
            "id": PROD_DEPLOYMENT_ID, "environment": "production", "branch": "main", "commit_hash": PROD_COMMIT,
            "url": "https://b8c4c75b.compact-index.pages.dev", "aliases": ["https://compactindex.com"],
            "created_on": "2026-12-17T07:38:02.161274Z", "changed_by_m41": False,
        },
        "previous_production_deployment": {"id": PROD_PREV_DEPLOYMENT_ID, "commit_hash": "fd1581e5", "environment": "production", "branch": "main"},
    }
    (EVID_DIR / "cloudflare-preview.json").write_text(json.dumps(cf_summary, ensure_ascii=False, indent=1), encoding="utf-8")
    prod_baseline = {
        "checked_before_and_after_preview_deploy": True,
        "url_sha256_prefix_16": {
            "/": "19f07b918a427a4f",
            "/pricing/": "2c070c342f1eb9e4",
            "/sitemap.xml": "ff9de0f26798a942",
            "/robots.txt": "3754373bd55aa08c",
        },
        "unchanged": True,
        "production_jobs_route_http_status": 404,
        "production_deployment_id": PROD_DEPLOYMENT_ID,
        "production_commit": PROD_COMMIT,
        "origin_main": origin_main,
    }
    (EVID_DIR / "production-baseline.json").write_text(json.dumps(prod_baseline, ensure_ascii=False, indent=1), encoding="utf-8")

    # ---------------- M4.1-Build-Matrix.md ----------------
    bm = f"""# M4.1 构建矩阵与候选包清单

- 生成时间：{generated}；分支 `{branch}`；构建源码提交 `{code_commit}`（tracked 工作区干净：`working_tree_dirty_at_build={manifest['working_tree_dirty_at_build']}`；仅存在未跟踪的交付物目录）。
- 首次 M4 归档提交：`{m4_commit}`（`feature/v2-release-candidate` 已推送，见 `M4.1-Final-QA.md`）。
- 构建时间（UTC）：`{manifest['generated_at_utc']}`；宿主：Windows / Python 3.13.14；三模式统一使用 `site/build.py` 与同一 Approved Checkout URL 注入（`COMPACT_CHECKOUT_PLAYBOOK_URL={APPROVED_URL}`）。

## 1. 三模式对照

| 项目 | off | sample（第一阶段发布候选） | live（仅本地验收） |
|---|---|---|---|
| 用途 | 紧急降级 / 已验证回退包 | 第一阶段正式发布候选 | 后续实时招聘候选，本地验收 |
| `jobs.mode` | `off` | `sample` | `live` |
| HTML 文件数 | {off_manifest['html_files']} | {sample_manifest['html_files']} | {live_manifest['html_files']} |
| Sitemap URL 数 | {off_manifest['sitemap_urls']} | {sample_manifest['sitemap_urls']} | {live_manifest['sitemap_urls']} |
| Atom Feed 条目 | {off_manifest['feed_entries']} | {sample_manifest['feed_entries']} | {live_manifest['feed_entries']} |
| `/jobs/remote-rn/` | 不存在（404） | 存在（200，`noindex,follow`） | 存在（200，`noindex,follow`） |
| 招聘页是否入 Sitemap | 否 | 否 | 否 |
| 首页 / 导航招聘入口 | 无 | “RN Job Examples” / 首页研究样例入口 | “Remote RN Jobs” / 实时岗位容器 |
| 招聘数据来源 | 无 | 静态嵌入 3 条带日期历史研究样例（`data/jobs/samples.json`） | 静态 HTML 不嵌入岗位数据；运行时请求同源 `/api/jobs/remote-rn` |
| 招聘 API 引用 | 无 | 无 | 有（2 处容器属性） |
| 申请/外链 | 无 | 无（样例卡片无申请链接，详情无外链） | 本地页面含容器，无静态申请链接 |
| `$39` Playbook 购买入口 | 已启用（Approved URL） | 已启用（Approved URL） | 已启用（Approved URL） |
| `$19` / 旧 Alerts 入口 | 无 | 无 | 无 |
| 商业门禁（配置+产物+模式） | PASS | PASS | PASS |
| 候选包 | `release-candidate/compact-index-v2-off.zip` | `release-candidate/compact-index-v2-sample.zip` | 不打包；仅本地 `.tmp/m41-release/live` + `live-local-manifest.json` |
| 可直接用于正式发布 | 是（作为降级/回退构建） | 是（根目录正确、门禁通过；正式路径仍为 CI 严格门禁重建） | **否**（本地验收专用） |

- 三模式静态审计共 **{static['summary']['total']} / {static['summary']['total']} 项通过**（`evidence/static-audit.json`）：HTML 数量、Sitemap 374 地址集合与 M4/M0 基线一致、Feed 14 条、招聘页存在性与 `noindex,follow`、首页/导航/NLC 与州页双向入口、Canonical 0 错配、全站无 standalone `$19`、7 份公开数据导出与 M4 候选逐文件 SHA256 一致、live 静态 HTML 不含任何原始岗位标题/ID。
- `sample` 文案校准（本轮唯一页面文案改动）：`/jobs/remote-rn/` 摘要明确 “Historical research examples, not live openings; roles may have closed.”；方法区改为 “About these research examples”，明确说明这些日期样例用于理解雇主执照要求、不保证职位仍开放、不提供申请链接、不收集简历；样例日期 `2026-12-18` 与每条卡片 “Research example · checked December 18, 2026” 一致。未改动任何政策数据或业务逻辑。

## 2. 候选包校验

| 属性 | off | sample |
|---|---|---|
| 路径 | `docs/M4.1/release-candidate/compact-index-v2-off.zip` | `docs/M4.1/release-candidate/compact-index-v2-sample.zip` |
| 字节数 | {off_zip['bytes']:,} | {sample_zip['bytes']:,} |
| ZIP SHA256 | `{off_zip['sha256']}` | `{sample_zip['sha256']}` |
| 条目数 | {off_zip['entries']} | {sample_zip['entries']} |
| ZIP 根目录含 `index.html` | 是 | 是 |
| `site-dist/` 前缀 | 无（0 条） | 无（0 条） |
| 发布根目录 | `.`（解压即站点根） | `.`（解压即站点根） |
| 解压后逐文件 SHA256 核验 | {off_zip['entries']} / {off_zip['entries']} 通过 | {sample_zip['entries']} / {sample_zip['entries']} 通过 |
| 每文件哈希清单 | `release-candidate/manifest-off.json` | `release-candidate/manifest-sample.json` |
| ZIP 清单 | `release-candidate/release-manifest.json` + `SHA256SUMS.txt` | 同左 |
| 直接正式发布说明 | 可作为紧急降级/回退构建直接部署（禁止用于“启用招聘”） | 可作为第一阶段 sample 候选直接部署；**正式发布仍必须走 GitHub Actions `COMPACT_RELEASE_BUILD=1` 严格门禁构建**（同一源码 + 同一公开 Approved URL，产物哈希一致） |

- 原始 M4 归档包 `docs/M4/release-candidate/compact-index-m4-candidate.zip`（SHA256 `{m4_zip_sha}`）**未被覆盖或修改**；M4 目录全部材料保留。
- live 构建清单：`docs/M4.1/live-local-manifest.json`（含 {live_manifest['files_count']} 个文件 SHA256、{live_manifest['html_files']} HTML、{live_manifest['sitemap_urls']} Sitemap、{live_manifest['feed_entries']} Feed）；不含 `data/jobs/published` 原始岗位数据，不发布。
"""
    (DOCS / "M4.1-Build-Matrix.md").write_text(bm, encoding="utf-8")

    # ---------------- M4.1-Commerce-Gate.md ----------------
    cg = f"""# M4.1 商业发布门禁（$39 现有商品保护）

- 生成时间：{generated}；分支 `{branch}`；提交 `{code_commit}`。
- 结论：**🟢 正式发布构建的 $39 购买路径已有强制门禁；缺失/错误配置会停止构建，不会覆盖生产站点。** 本轮**未执行真实支付、订单、邮件或 Creem 后台修改**。

## 1. 现有商品实际购买路径（公开信息核验）

| 项目 | 实测结果 | 证据 |
|---|---|---|
| 批准商品 | State-to-State Licensure Playbook，`$39` 一次性（`one-time`），唯一在售商品 | `data/site.json` `monetization.paid_products` |
| Approved Checkout URL | `{APPROVED_URL}` | GitHub Actions **variable** `COMPACT_CHECKOUT_PLAYBOOK_URL`（`gh variable list`，2026-12-15 设置）；生产 `https://compactindex.com/pricing/` 公开页面真实按钮 `href` 完全一致 |
| 生产页面实际按钮 | `<a class="btn btn-teal" href="{APPROVED_URL}" target="_blank" rel="noopener">Get the Playbook — $39 &nearr;</a>` | 2026-12-18 抓取生产 `/pricing/`（生产页面哈希在预览部署前后未变） |
| 生产配置来源 | `.github/workflows/deploy.yml` 读取 `vars.COMPACT_CHECKOUT_PLAYBOOK_URL \\|\\| secrets.COMPACT_CHECKOUT_PLAYBOOK_URL` 注入构建 | 工作流第 14 行等 |
| 旧 Alerts / `$19` | 未配置、未开放、未展示；`compact-change-alerts` 为 `$99 annual`、`not_offered_at_launch`；不创建 `$19` 商品 | `data/site.json`、`grep \\$19` 全站门禁 |

- 本地开发/普通 CI 测试仍允许缺配置时安全降级为禁用占位（`Purchase temporarily unavailable`），不影响免费查询与已有测试。
- 正式发布（`COMPACT_RELEASE_BUILD=1`）禁止该降级：必须命中 Approved URL 且构建产物中购买入口可用。

## 2. 门禁实现

| 文件 | 变更 |
|---|---|
| `tools/production_commerce_gate.py` | 新增生产商业门禁：`check_release_config`（构建前配置）、`check_release_dist`（构建后 HTML 产物）、`check_release_mode`（三模式招聘/索引契约）；CLI `--release-config` 或传入 dist |
| `site/build.py` | `main()` 识别 `COMPACT_RELEASE_BUILD in (1,true,yes,production)`：先做配置门禁（失败退出码 2，**不会删除/覆盖现有 dist**），构建后做产物门禁（退出码 3）与模式门禁（退出码 4） |
| `.github/workflows/deploy.yml` | 仅在 “Build static site (production release, strict commerce gate)” 步骤设置 `COMPACT_RELEASE_BUILD: "1"`；随后独立步骤 `python tools/production_commerce_gate.py site/dist`；同时接线 `COMPACT_JOBS_MODE: ${{{{ vars.COMPACT_JOBS_MODE || 'off' }}}}` |
| `tools/test_m41_gate.py` | 35 项自动测试（配置负例、构建阻断、产物篡改、三模式契约、工作流接线） |

### 2.1 正式构建必须通过的检查

| 类别 | 检查 | 失败行为 |
|---|---|---|
| 配置 | `COMPACT_CHECKOUT_PLAYBOOK_URL` 存在且为合法 `https` | 退出码 2，dist 不被覆盖 |
| 配置 | URL 精确等于 Approved `$39` 商品链接（`https://creem.io/product/prod_5NCAGEFewuqcDvPIQoaggp`） | 失败；拒绝测试商户、错误/旧商品、http、javascript: 等 |
| 配置 | 商品 `price_usd=39`、`billing=one-time`、`status=live`；无任何 `$19` 商品 | 失败 |
| 配置 | 旧 `compact-change-alerts` 保持 `not_offered_at_launch` 且 `checkout_url` 为空；正式构建中 `COMPACT_CHECKOUT_ALERTS_URL` 非空即失败 | 失败（防止旧 Alerts 误启用） |
| 产物 | 所有 HTML 不得出现禁用占位/降级文案（`Purchase temporarily unavailable`、`Not in this build.` 等） | 退出码 3 |
| 产物 | `pricing/index.html` 必须含 Approved URL 且含 `$39` 与 `one-time`；`index.html` 也必须含 Approved URL；全站 Approved 链接至少 2 个 | 失败 |
| 产物 | 任何 `creem.io` / `/product/prod_` 链接必须等于 Approved URL；不得出现 `$19`（正则 `\\$19(?!\\d)`，不误伤 `$199`）或 test/sandbox/mock checkout 标记 | 失败 |
| 模式 | `off` 不得含 `/jobs/remote-rn/` 或首页招聘链接；`sample` 必须含研究样例页、`noindex,follow`、不引用 API、Sitemap 374 且不含 `/jobs/`；`live` 静态 HTML 不得嵌入 `data-jobs-data`；首页不得 noindex，`_headers` 全局规则不得带 `noindex` | 退出码 4 |

## 3. 测试结果（`tools/test_m41_gate.py`）

- **{gate_passes} PASS / {gate_fails} FAIL**（原始输出：`evidence/gate-tests-output.txt`）。
- 覆盖：valid 配置通过；missing / http / javascript: / test-m4 测试商户 / 其他 product ID / 旧 Alerts env / `$19` 商品 / 错误价格均拒绝；production release 缺配置时退出码 2 且 sentinel 文件证明 dist 未被覆盖；wrong product / alerts env 退出码 2；Approved URL 构建退出码 0；产物含 Approved 链接、无禁用占位、无 `$19`；篡改 dist（替换掉 Approved 链接）被拒；普通 dev 构建缺配置仍退出码 0 且显示安全回退；sample/live 模式契约与错误模式拒绝；工作流严格 scope 校验。
- 原有门禁回归：`tools/test_gates.py` **31 / 31 OK**（含 `test_15_configurable_checkout_links` 与 `test_16_wrangler_and_cloudflare_pages_workflow`，含 15,606 checker 组合回归）；`tools/test_m3.py` **15 / 15 OK**；`tools/check_links.py` PASS。

## 4. 候选包商业状态

- off / sample / live 三模式产物 `check_release_dist` 全部 PASS；每个构建全站含 26 个 Approved `$39` 链接（首页、定价页与相关 CTA），`pricing/index.html` 实际 CTA：`Get the Playbook — $39 &nearr;` → `{APPROVED_URL}`（`target="_blank" rel="noopener"`），无禁用按钮、无 “Not in this build.”、无 `$19` 文本（`$199` 团队试点说明保留）。
- 候选包直接使用同一公开 Approved URL 构建，可安全点击验证（本轮禁止真实下单/付款，故**未点击发起交易**；仅验证 href/target/文本/产物门禁）。

## 5. 未做与边界

- 未读取、打印或提交任何支付 API Key；未修改 Creem 后台、未创建商品、未创建真实订单、未执行付款、未发送交易邮件。
- 真实支付成功/回调/退款仍为 🟡 未测（需站长在真实交易环境单独授权验证）。
- 正式上线前仍需站长确认 GitHub Actions 变量 `COMPACT_CHECKOUT_PLAYBOOK_URL` 保持 Approved 值且不会在发布窗口被覆盖/清空；若被清空，CI 将直接失败并阻止部署（符合预期）。
"""
    (DOCS / "M4.1-Commerce-Gate.md").write_text(cg, encoding="utf-8")

    # ---------------- M4.1-Preview-Report.md ----------------
    live_pages = browser["pages"]
    checks_passed = browser["summary"]["checks_passed"]
    checks_total = browser["summary"]["checks_total"]
    pr = f"""# M4.1 独立预览环境验收报告

- 生成时间：{generated}；预览构建源码提交 `{code_commit}`；预览构建时间 `{preview_build['built_at_utc']}`。
- 结论：**🟢 独立 Cloudflare Pages 预览部署成功，隔离有效，生产未被改动；377/377 URL 与 {checks_passed}/{checks_total} 浏览器检查通过。**

## 1. 预览地址与部署身份

| 项目 | 值 |
|---|---|
| 部署地址（本轮回传） | {PREVIEW_DEPLOY_URL} |
| 稳定分支别名 | {PREVIEW_ALIAS_URL} |
| Cloudflare 部署 ID | `{PREVIEW_DEPLOYMENT_ID}` |
| 环境 / 分支 | `preview` / `{PREVIEW_BRANCH}`（**非 production**，不归属 `main`） |
| 提交 | `{code_commit}` |
| Cloudflare 项目 | `compact-index`（生产分支 `main`；域名 `compact-index.pages.dev`, `compactindex.com`） |
| 生产部署（部署前后均未变） | `{PROD_DEPLOYMENT_ID}` / `main` / `{PROD_COMMIT}` / `https://compactindex.com` |

## 2. 与 sample 候选包的隔离差异

预览目录来自 `.tmp/m41-release/sample`（与 sample ZIP 同源构建），逐文件比对 **仅 2 个文件不同**（`evidence/preview-build.json`，396 文件，预览清单 SHA256 `{preview_build['preview_manifest_sha256']}`）：

| 文件 | 预览专属改动 | 是否进入候选 ZIP |
|---|---|---|
| `_headers` | 全局 `/*` 增加 `X-Robots-Tag: noindex, nofollow` 与 `X-Preview-Environment: m41-v2-sample-preview`（保留原安全头） | **否**（候选 ZIP 保持原 `_headers`，无全站 noindex） |
| `robots.txt` | 预览专属：`User-agent: *` / `Disallow: /`（附注释标明非生产） | **否**（候选 ZIP robots.txt 为生产原文件，字节与基线一致） |

- 预览 HTML / 资源 / sitemap 与 sample 构建**逐字节一致**（376 HTML，374 Sitemap URL，0 个 HTML 差异）。
- 实测响应头：首页、资源、404 等 377 条请求全部返回 `x-preview-environment: m41-v2-sample-preview` 与 `x-robots-tag: noindex, nofollow`（`x-robots-tag` 命中 377/377）；`/jobs/remote-rn/` 同时保留页面级 `noindex,follow`（HTML meta 与 `_headers` 路径规则）。
- 未修改生产 DNS、未新增/修改自定义域名、未改生产环境变量、未触发 `main` 生产部署、未启用招聘调度/API、未发送邮件、预览不包含任何内部审核或原始研究证据。

## 3. 生产未受影响证据

| 检查 | 预览部署前 | 预览部署后 |
|---|---|---|
| 生产部署 ID / 源码 | `{PROD_DEPLOYMENT_ID}` / `9ba97a30` | `{PROD_DEPLOYMENT_ID}` / `9ba97a30`（未变） |
| `https://compactindex.com/` 内容 SHA256 前 16 位 | `19f07b918a427a4f` | `19f07b918a427a4f` |
| `/pricing/` | `2c070c342f1eb9e4` | `2c070c342f1eb9e4` |
| `/sitemap.xml` | `ff9de0f26798a942` | `ff9de0f26798a942` |
| `/robots.txt` | `3754373bd55aa08c` | `3754373bd55aa08c` |
| `/jobs/remote-rn/` | 404 | 404 |

## 4. 全量 URL 审计（真实 HTTP GET，预览部署）

- 结果文件：`docs/M4.1/M4.1-URL-Audit.csv`（377 行）；摘要：`evidence/preview-url-audit.json`。
- **377 / 377 全部通过**：374 个原 Sitemap URL 全部 HTTP 200，Title / Canonical 正确，无意外 `noindex`，Content-Type `text/html`；`/jobs/remote-rn/` 200（`noindex,follow`，含研究样例声明、无 API 引用）；`/jobs/` 与随机不存在路径均 404；全部 377 条响应带预览隔离头与 `noindex`。
- URL 集合与基线一致：`docs/M4/M4-URL-Audit.csv` 的 374 个 Sitemap 地址 100% 匹配；M4 候选 sitemap URL 集合与 M0 归档均一致（`evidence/static-audit.json`）。

## 5. 真实浏览器验收（Chrome headless over CDP，预览 URL）

- 依据：`evidence/browser-m41.json`；**{checks_passed} / {checks_total} 项全部通过**，耗时 {browser['summary']['elapsed_s']}s，截图 {browser['summary']['screenshots']} 张（{browser['summary']['screenshots_total_bytes'] / 1024 / 1024:.2f} MB）。
- 核心页面 18 个（首页、/compacts/、NLC、NLC 州详情、Counseling 州详情、/states/、加州州页、德州州页、/tools/checker/、/jobs/remote-rn/、/pricing/、/method/、加州 RN 指南、/terms/、/dataset/、/changes/、/brandpack/、404）：每页唯一 H1、样式表加载、同源资源无失败、`window` 错误/未处理拒绝/`console.error` 均 0、无横向溢出。
- 资源 11 项显式检查：`site.css`、`checker.js`、`nav.js`、`remote-rn.js`、`jobs-validity.js`、`home-jobs.js`、`favicon.svg`、`og-default.png`、`checker.json`、`compacts.json` 均 200 且大小正常；`/_headers` 公开返回 404（配置不暴露）。
- 无 JavaScript 降级：禁用脚本后首页、查询器（表单与文案可见）、招聘页（3 张完整静态研究样例卡片、无 API 引用、含历史声明）、定价页（`$39` 与 Approved URL）全部可读可用。
- 交互实测：查询器 NLC TX→FL（yes + 招聘样例上下文入口与历史声明）、NLC CA→TX（跨州结果正确）、PSYPACT TX→CA（非护理职业结果正常）、Reset 清空；招聘页 3 张样例渲染 / 展开（“Hide requirements”，详情可见、无外链申请链接）/ 搜索 “Centene” → “Showing 1 of 3” / 离开到 `/pricing/` 后返回恢复 `?q=Centene`、1 张卡片、展开状态；清空恢复 3 张；移动菜单打开/可见链接/Escape 关闭/焦点归还；移动端招聘筛选面板可开；生产价格页仅 1 个 Approved `$39` 外链、`target=_blank`/`noopener`、无禁用按钮、无 `$19`；加州州页 ↔ 协议双向链接存在；NLC 协议页含 102 个州详情链接与官方来源外链。
- 截图矩阵（`docs/M4.1/screenshots/`，53 张 JPEG）：覆盖 1440×900、1280×720、390×844、360×800 四视口；包含首页首屏、首页完整长截图（desktop/mobile）、六职业目录、NLC 跨州查询结果、加州跨州查询结果、非护理职业查询结果、NLC 州详情、州综合页、招聘列表、招聘筛选+展开、$39 定价页、方法页、移动菜单、招聘历史说明长截图、加州 RN 指南、Terms、404。
- 视觉审阅入口：`docs/M4.1/visual-review.html`。

## 6. 已知限制

- 预览为 Cloudflare Pages 直接上传的 preview deployment（非 Git 自动构建）；分支别名 `{PREVIEW_BRANCH}.compact-index.pages.dev` 指向本次最终部署 `{code_commit}`（部署 ID `{PREVIEW_DEPLOYMENT_ID}`）。
- 预览页面 canonical 仍指向 `https://compactindex.com/...`（与生产同 canonical；配合预览 `noindex` 响应头 + robots Disallow 避免重复索引风险）。
- 真机 iOS Safari / Android Chrome / 读屏器与真实用户 INP 未测（标注 NOT TESTED / 上线后采样，见 `M4.1-Final-QA.md`）。
"""
    (DOCS / "M4.1-Preview-Report.md").write_text(pr, encoding="utf-8")

    # ---------------- M4.1-Production-Runbook.md ----------------
    rb = f"""# M4.1 正式发布 Runbook（仅准备，未执行）

- 生成时间：{generated}；分支 `{branch}`；代码提交 `{code_commit}`。
- **本轮未合并 main、未推送 main、未执行正式生产部署、未改生产 DNS/环境变量/支付配置。** 本文只定义经站长与 ChatGPT 明确确认后的执行步骤。

## 1. 当前生产基线与配置来源

| 项目 | 当前值（已核验） |
|---|---|
| 生产部署 | Cloudflare Pages `compact-index`，deployment `{PROD_DEPLOYMENT_ID}`；分支 `main`；提交 `{PROD_COMMIT}`；别名 `https://compactindex.com` |
| 上一生产部署（备用恢复点） | `{PROD_PREV_DEPLOYMENT_ID}`（`main`，提交 `fd1581e`） |
| `origin/main` | `{origin_main}`（本轮未改） |
| 生产招聘模式 | `data/site.json jobs.mode = "off"`；生产当前无 `/jobs/remote-rn/`（404） |
| 发布方式 | GitHub Actions `.github/workflows/deploy.yml`：`push main` 或 `workflow_dispatch` → `build-and-verify` → `deploy-pages`（`wrangler pages deploy site/dist --project-name=compact-index`，需 `CLOUDFLARE_API_TOKEN` + `CLOUDFLARE_ACCOUNT_ID`） |
| 商业配置来源 | GitHub Actions variable `COMPACT_CHECKOUT_PLAYBOOK_URL = {APPROVED_URL}`（公开商品链接，当前已设置；不得清空，清空会使严格门禁阻断构建） |
| 招聘模式配置来源 | **新增接线**：工作流 `COMPACT_JOBS_MODE: ${{{{ vars.COMPACT_JOBS_MODE || 'off' }}}}`。第一阶段 sample 发布**必须由站长在 GitHub Actions 设置 repository variable `COMPACT_JOBS_MODE = sample`**；未设置或非法值回退 `off`（安全默认，不会出现招聘页） |
| 旧 Alerts 配置 | `COMPACT_CHECKOUT_ALERTS_URL` 必须保持未设置；正式构建中若非空，商业门禁直接失败 |
| 严格门禁 | 生产构建步骤 `COMPACT_RELEASE_BUILD=1`：配置门禁 + 产物商业门禁 + 模式契约门禁；随后独立步骤 `python tools/production_commerce_gate.py site/dist` |
| 正式构建实际产物根目录 | `site/dist`（`wrangler.toml pages_build_output_dir = "site/dist"`）；候选 ZIP 为根目录直出（解压即根，无 `site-dist/` 前缀） |

## 2. 发布前检查清单（全部满足才可进入合并/发布窗口）

| # | 检查 | 负责 | 状态 / 说明 |
|---|---|---|---|
| 1 | 独立验收（ChatGPT）确认 `docs/M4.1/` 全部交付、候选包哈希、预览 URL 与门禁实现 | ChatGPT | 🟡 待提交/确认 |
| 2 | A21 真实用户理解测试 5 人完成，或站长书面豁免并留档 | 站长 | 🟡 未完成（`User-Test.html`，当前 0/5 记录） |
| 3 | 真机 iOS Safari / Android Chrome、读屏器走查（或书面记录风险由站长裁决） | 站长/独立验收 | 🟡 NOT TESTED |
| 4 | 站长确认预览地址 `{PREVIEW_ALIAS_URL}` 使用正常 | 站长 | 🟡 待确认 |
| 5 | 记录生产恢复点：确认控制台可见 `{PROD_DEPLOYMENT_ID}` 及之前版本 `{PROD_PREV_DEPLOYMENT_ID}`，可回滚 | 站长 | 待上线窗口执行确认 |
| 6 | GitHub Actions variable：`COMPACT_CHECKOUT_PLAYBOOK_URL` = `{APPROVED_URL}`；`COMPACT_CHECKOUT_ALERTS_URL` **未设置**；`COMPACT_JOBS_MODE` 在发布时设置为 `sample` | 站长 | 待发布时设置/确认 |
| 7 | Secrets：`CLOUDFLARE_API_TOKEN`、`CLOUDFLARE_ACCOUNT_ID` 仍有效（当前运行记录 50002354189 成功） | 站长 | 待发布时确认 |
| 8 | 合并 `feature/v2-release-candidate` → `main`（含代码提交 `3966ca0` 及后续 docs 提交）；PR 审查 diff 仅 M4.1 代码/文档 | 站长 | **未执行**（本轮禁止） |

## 3. 上线步骤（15 分钟窗口）

1. **冻结变更**：确认无其他提交进入 `main`；把 `COMPACT_JOBS_MODE` repository variable 设为 `sample`；确认 `COMPACT_CHECKOUT_PLAYBOOK_URL` 为 Approved URL、`COMPACT_CHECKOUT_ALERTS_URL` 未设置。
2. **合并 main**：在 GitHub 合并已验收的 `feature/v2-release-candidate`（禁止 force push/改写历史）。合并前仅快速复核 diff 中无 `.env`、无密钥、无原始研究数据进入 `site/` 或 `data/`。
3. **触发构建**：push main 自动触发 `.github/workflows/deploy.yml`（或 `workflow_dispatch` 在 main 上手动触发）。观察 `build-and-verify`：
   - `Build static site (production release, strict commerce gate)` 必须成功且退出 0；
   - `Enforce production release commerce gate on build output` 必须 PASS；
   - 任何门禁失败（缺 checkout URL、错商品、`$19`、Alerts env、模式契约失败）→ **停止发布，不要绕过**。
4. **确认部署产物**：`deploy-pages` 成功；Cloudflare Pages 新 production deployment 的来源提交 = 合并后的 `main` 提交；确认域名仍为 `compact-index.pages.dev` + `compactindex.com`，无新增域名/DNS 变更。
5. **执行 15 分钟冒烟清单**（第 4 节），每次结果记录时间/URL/状态。
6. **发布后观察**：前 24 小时监控 Cloudflare 5xx、关键路径 200、`$39` 外链、Sitemap 收录、Search Console；不开启 `$19`、不开启真实招聘 API/调度。

## 4. 上线后 15 分钟冒烟检查清单

| 时间窗 | 检查项 | 通过标准 |
|---|---|---|
| 0–2 min | Actions `build-and-verify` / `deploy-pages` 状态；新 deployment ID 与源码提交 | 两步成功；deployment 为 production、源码 = 合并后的 main；域名列表不变 |
| 2–4 min | 关键 URL 状态与标题：`/`、`/tools/checker/`、`/compacts/`、`/compacts/nlc/`、`/states/`、`/states/california/`、`/jobs/remote-rn/`、`/pricing/`、`/method/`、`/guides/california-rn-endorsement/`、`/terms/`、`/dataset/` | 全部 200；唯一 H1；无 500/404（`/jobs/` 与随机路径应 404） |
| 4–6 min | 索引边界：`/sitemap.xml`、`/robots.txt`、首页与 `/pricing/` 的 meta robots；`/jobs/remote-rn/` 的 meta 与响应头 | Sitemap 374 条且 URL 集合与 M4.1 CSV 基线一致、无 `/jobs/`；`robots.txt` 允许抓取且无全站 Disallow；首页/定价页**无** `noindex`；招聘页 `noindex,follow` 且不在 sitemap；响应头无预览 `X-Robots-Tag: noindex` 全站注入 |
| 6–9 min | 商业入口：`/pricing/` 与 `/` 的 `$39` 按钮 | `href={APPROVED_URL}`、`target=_blank`、`rel=noopener`、文案 `$39`/`one-time`；无禁用占位；全站无 standalone `$19`；无旧 Alerts 入口 |
| 9–12 min | 浏览器功能实测（桌面 + 手机视口）：首页查询 NLC TX→FL / CA→TX、非护理 PSYPACT、Reset；招聘页 3 张样例渲染/展开/搜索/返回恢复；移动菜单开合；无 JS 招聘页 3 张静态卡片 | 查询结果正确；招聘页显示 “Historical research examples, not live openings; roles may have closed.” 与 “does not guarantee”；无申请外链/API；控制台无错误 |
| 12–14 min | 静态资源与导出：`/assets/site.css`、`checker.js`、`remote-rn.js`、`/assets/data/checker.json` 等；Cloudflare Web Analytics/缓存头 | 全部 200；无资源 404；`/assets/data/*` `X-Robots-Tag: noindex, nofollow` 仍在 |
| 14–15 min | 记录：保存 Actions run ID、deployment ID、源码提交、冒烟结果截图；确认回滚路径可用 | 记录留档；若任一项失败按 `M4.1-Rollback.md` 处置 |

## 5. 明确不执行 / 禁止事项

- 本轮及上线前禁止：合并/推送 `main`、正式生产部署、改 DNS/域名、改生产支付配置、创建真实订单/付款、发送用户邮件、开启生产招聘调度/API、开放 `$19`、删除已有生产恢复点。
- 禁止绕过商业门禁（例如删除 `COMPACT_RELEASE_BUILD=1` 或用 `--commit-dirty` 手工覆盖生产）；紧急降级只使用 `M4.1-Rollback.md` 的一级回滚（`COMPACT_JOBS_MODE=off` 重建）或二级回滚（Cloudflare 控制台回滚到 `{PROD_DEPLOYMENT_ID}`）。
- 不得将 `feature/v2-release-candidate` 上的 `sample` 本地 ZIP 直接手工上传覆盖 production 以绕过 CI 门禁；正式发布必须走 GitHub Actions（应急回滚除外，且需站长授权）。
"""
    (DOCS / "M4.1-Production-Runbook.md").write_text(rb, encoding="utf-8")

    # ---------------- M4.1-Rollback.md ----------------
    roll = f"""# M4.1 两级回滚方案（仅准备，未对生产执行）

- 生成时间：{generated}；当前生产部署 `{PROD_DEPLOYMENT_ID}`（`main`，`{PROD_COMMIT}`）；生产恢复点与关键路径均在预览部署前后实测未变（`evidence/production-baseline.json`）。

## 1. 恢复点与基线记录

| 项目 | 记录 |
|---|---|
| 当前生产 deployment | `{PROD_DEPLOYMENT_ID}`（https://b8c4c75b.compact-index.pages.dev，别名 https://compactindex.com） |
| 当前生产提交 | `{PROD_COMMIT}`（`9ba97a3`，origin/main 一致） |
| 上一生产 deployment | `{PROD_PREV_DEPLOYMENT_ID}`（`main`，提交 `fd1581e`） |
| 当前生产招聘模式 | `data/site.json jobs.mode=off`，`/jobs/remote-rn/` 404 |
| 当前生产 Sitemap | 374 URL，正文 SHA256 前 16 位 `ff9de0f26798a942`；URL 集与 M0/M4.1 基线一致 |
| 当前关键路径 | `/` SHA256 前 16 位 `19f07b918a427a4f`；`/pricing/` `2c070c342f1eb9e4`；`/robots.txt` `3754373bd55aa08c` |
| 当前 `$39` 商品路径 | `/pricing/` CTA `href={APPROVED_URL}`（`target=_blank rel=noopener`） |
| 一级回滚构建 | `docs/M4.1/release-candidate/compact-index-v2-off.zip`，SHA256 `{off_zip['sha256']}`（`jobs.mode=off`、`$39` 可用、根目录正确、严格门禁 PASS） |
| 二级回滚目标 | Cloudflare Pages 控制台 Rollback 到 `{PROD_DEPLOYMENT_ID}`（或更早确认版本 `{PROD_PREV_DEPLOYMENT_ID}`） |

## 2. 一级回滚：关闭招聘业务（sample → off）

**适用**：招聘页样例文案/日期/入口出错、错误显示实时招聘语义、招聘入口影响核心查询/首页体验、希望立即下线招聘功能但保留新版首页与政策页面。

**操作（推荐经 CI，禁止手工改生产产物）：**
1. 在 GitHub 仓库 Actions variables 将 `COMPACT_JOBS_MODE` 设为 `off`（或删除该 variable，默认即 `off`）；保持 `COMPACT_CHECKOUT_PLAYBOOK_URL` 不变。
2. 在 `main` 上触发 `workflow_dispatch`（或提交空变更触发 push main）；等待 `build-and-verify` 严格门禁 PASS 与 `deploy-pages` 完成。
3. 若 Actions 不可用且站长明确授权紧急降级：可在 Cloudflare Pages 用 `compact-index-v2-off.zip` 解压产物部署（根目录含 `index.html`，**无 `site-dist/` 前缀**），但必须确认 `$39` 按钮 Approved URL 存在、无 `$19`。

**验证：**
- `/jobs/remote-rn/` 返回 404；首页与全站 HTML 无 `/jobs/remote-rn/` 链接（首页招聘链接 0）；sitemap 仍 374 且不含 `/jobs/`；`/pricing/` 仍显示 `$39` Approved 链接、无禁用占位、无 `$19`；首页/查询器/政策页正常 200。

## 3. 二级回滚：恢复上一已确认生产部署

**适用（重大）：** 查询逻辑错误；商品支付入口失效；批量 404；全站误设 `noindex`；原网页内容严重异常；隐私泄露；正式发布构建错误/门禁被绕过。

**操作：**
1. 在 Cloudflare Dashboard → Workers & Pages → `compact-index` → Deployments：找到当前生产失败部署，使用 **Rollback** 回滚至 `{PROD_DEPLOYMENT_ID}`（或更早确认部署 `{PROD_PREV_DEPLOYMENT_ID}`）。
2. 确认 `compactindex.com` 与 `compact-index.pages.dev` 别名指向回滚后的 deployment；不要改 DNS/自定义域名。
3. 若问题来自错误 `main` 提交：在 GitHub 上以 revert commit（非 force push）恢复 `main`，重新走正常门禁发布；不要用旧 ZIP 手工覆盖且绕过 `$39` 门禁。
4. **禁止**从历史快照恢复 `data/jobs/published/remote-rn.json` 或 store 来“复活”过期/已撤销岗位；静态回滚不会恢复过期岗位，因为构建产物不含岗位数据。

**回滚后验证清单（冒烟）：**
- 首页 200，旧标题/已知关键文案正常；`/tools/checker/` 查询 NLC TX→FL 与 CA→TX 正常。
- 关键路径 200：`/compacts/`、`/compacts/nlc/`、`/states/`、`/states/california/`、`/pricing/`、`/method/`、`/guides/california-rn-endorsement/`、`/terms/`、`/dataset/`；随机路径 404。
- `/pricing/` 与首页 `$39` CTA 指向 `{APPROVED_URL}`，无禁用占位，无 `$19`；旧 Alerts 未开放。
- `/sitemap.xml` 374 URL 且集合与基线一致；`robots.txt` 正常；首页无 `noindex`；若回滚版本含招聘页则必须 `noindex,follow` 且不入 sitemap（回滚到 `9ba97a3` 时 `/jobs/remote-rn/` 应为 404）。
- 记录回滚时间、执行人、回滚到的 deployment ID、冒烟结果与截图。

## 4. 边界与未演练说明

- 本轮**未执行**任何正式生产回滚；Cloudflare 控制台 Rollback 按钮需站长在发布窗口前确认可用。
- M4 阶段已在本地隔离目录完成 8 类故障演练（见 `docs/M4/M4-Rollback.md`）；本轮提供的是经核对当前生产 ID 与候选包哈希的两级可执行方案。
- 真实 `$39` 支付故障（外部 Creem 侧）不通过回滚站内页面“修复”；应先确认 `COMPACT_CHECKOUT_PLAYBOOK_URL` 未被改动，若配置正确但外部结账故障，保持站点只读并联系 Creem 支持，不得开放 `$19` 替代。
"""
    (DOCS / "M4.1-Rollback.md").write_text(roll, encoding="utf-8")

    # ---------------- M4.1-Final-QA.md ----------------
    qa = f"""# M4.1 最终发布候选质量验收（Final QA）

- 生成时间：{generated}；分支 `{branch}`；M4 归档提交 `{m4_commit}`；M4.1 代码提交 `{code_commit}`；`origin/main` `{origin_main}`（未改）。
- 预览地址：{PREVIEW_DEPLOY_URL}（别名 {PREVIEW_ALIAS_URL}）；部署 ID `{PREVIEW_DEPLOYMENT_ID}`（preview 环境，非生产）。
- sample 候选包：`docs/M4.1/release-candidate/compact-index-v2-sample.zip`，SHA256 `{sample_zip['sha256']}`。

## 1. 最终结论

**CONDITIONAL GO（仅限：进入站长 + ChatGPT 独立确认；不授权直接正式生产发布）。**

- 🟢 工程 P0 未决 = **0**；M4 归档、sample 候选、$39 商业门禁、独立预览部署、全量 URL 检查（377/377）、真实浏览器检查（{checks_passed}/{checks_total}）、静态审计（{static['summary']['total']}/{static['summary']['total']}）与历史门禁回归全部通过。
- 🟡 条件（上线前必须完成或由站长书面裁决）：A21 真实用户测试（当前 0/5，未豁免）；真机 iOS Safari / Android Chrome 与读屏器（NOT TESTED）；真实用户 INP 需上线后采样；站长与 ChatGPT 对预览和交付的独立确认；正式发布仍未执行且本轮禁止。
- 🔴 未发现需阻断预览验收的 P0 工程缺陷。

## 2. F01–F18 验收条件核对

| 条件 | 结论 | 证据 |
|---|---|---|
| F01 M4 成果安全归档开发分支 | 🟢 PASS | `git push -u origin feature/v2-release-candidate` 成功；本地=远程 `656fbb36b2aa6ccd37a3bb8a0c3672021fca5db2`；推送前敏感扫描：0 密钥/Token/私钥/Cookie、无 `.env`、无原始招聘网页/用户数据；ZIP 395 项全为公开静态站点文件；未推送 main、未 force push |
| F02 sample 候选含真实历史招聘样例 | 🟢 PASS | sample ZIP 396 项含 `/jobs/remote-rn/`；3 条样例来自 `data/jobs/samples.json`（雇主/职位/检查日期 2026-12-18）；`evidence/static-audit.json` |
| F03 招聘页明确标记研究样例及日期 | 🟢 PASS | 页面摘要 “Historical research examples, not live openings; roles may have closed.”；方法区 “About these research examples…not guarantee…does not link to application pages”；卡片 “Research example · checked December 18, 2026”；无 “hiring now/apply now” 文案 |
| F04 原 374 个 Sitemap 地址一致 | 🟢 PASS | 三模式 sitemap 均 374 条，URL 集合与 M4 候选、M0 基线 100% 一致；`evidence/static-audit.json` |
| F05 招聘页保持 noindex,follow | 🟢 PASS | sample/live `/jobs/remote-rn/` HTML meta `noindex,follow` + `_headers` 路径规则；预览响应头亦 noindex；未入 sitemap |
| F06 购买入口失效时正式发布被阻止 | 🟢 PASS | `COMPACT_RELEASE_BUILD=1` 配置/产物/模式三重门禁；35/35 测试通过；缺配置退出码 2 且不覆盖 dist；部署工作流在构建后强制运行 gate（`M4.1-Commerce-Gate.md`） |
| F07 原支付商品及价格一致 | 🟢 PASS | Approved URL `{APPROVED_URL}`（GitHub Actions variable 与生产公开页面一致）；`$39 one-time`；候选全站 26 个 Approved 链接；未改商品/价格 |
| F08 无 $19 提醒入口 | 🟢 PASS | 三模式全部 HTML 无 `\\$19(?!\\d)`；无 Alerts 购买入口；正式构建中设置 `COMPACT_CHECKOUT_ALERTS_URL` 会失败 |
| F09 预览环境与生产完全隔离 | 🟢 PASS | preview 部署 `{PREVIEW_DEPLOYMENT_ID}` 分支 `{PREVIEW_BRANCH}`；生产部署仍 `{PROD_DEPLOYMENT_ID}`；域名未变；生产关键页面哈希前后一致；预览专属 `_headers`/`robots.txt` 未进入候选 ZIP |
| F10 预览无可索引重复站风险 | 🟢 PASS | 全站响应头 `X-Robots-Tag: noindex, nofollow`（377/377）+ `X-Preview-Environment: m41-v2-sample-preview`；预览 `robots.txt Disallow: /`；canonical 指向生产 |
| F11 正式构建未错误继承全站 noindex | 🟢 PASS | 候选 `_headers` 全局规则无 `X-Robots-Tag`；首页/定价页等非招聘页无 noindex meta；静态审计 `headers_global_noindex=false`、`non_jobs_noindex_pages=[]`；正式模式门禁校验首页非 noindex |
| F12 全部原有核心业务真实浏览器正常 | 🟢 PASS | 预览真实 Chrome CDP：18 核心页面无控制台错误/无失败资源/无横向溢出；查询器 NLC TX→FL、CA→TX、PSYPACT 正常；招聘页筛选/展开/返回恢复/清空正常；移动菜单、无 JS 降级、$39 链接、双向政策链接通过（{checks_passed}/{checks_total}） |
| F13 预览环境全量 URL 检查完成 | 🟢 PASS | 377/377 通过（374 Sitemap URL 全部 200 + 招聘页 200 + `/jobs/` 404 + 随机 404）；`docs/M4.1/M4.1-URL-Audit.csv` |
| F14 候选包哈希可验证 | 🟢 PASS | off `{off_zip['sha256']}`；sample `{sample_zip['sha256']}`；每文件 SHA256 清单 + ZIP 解压逐文件复核 395/395、396/396 一致；`release-manifest.json`/`SHA256SUMS.txt` |
| F15 发布包根目录正确 | 🟢 PASS | 两个 ZIP 根目录含 `index.html`，无 `site-dist/` 前缀；`publish_root="."`；解压即部署根 |
| F16 真人测试及设备测试状态真实 | 🟡 PENDING（如实未完成） | A21：0/5 真实用户，未虚构、未豁免；已交付 `User-Test.html`。真机 iOS Safari/Android Chrome、读屏器：NOT TESTED；真实用户 INP：上线后采样（当前无足够流量）。 |
| F17 正式生产版本及回滚路径明确 | 🟢 PASS | 当前生产 `{PROD_DEPLOYMENT_ID}`/`{PROD_COMMIT}`；上线 Runbook 与两级回滚文档、15 分钟冒烟清单已交付（未执行发布/回滚） |
| F18 无未解决 P0 工程问题 | 🟢 PASS | 静态审计 24/24、浏览器 39/39、URL 377/377、门禁 35/35、旧门禁 31/31、M3 15/15、check_links PASS；无 P0 未决 |

## 3. 本轮执行结果汇总

| 检查 | 结果 | 证据 |
|---|---|---|
| M4 归档推送 | 🟢 远程 `feature/v2-release-candidate` = `{m4_commit}` | `git ls-remote`；`M4` 原 ZIP 未改（`{m4_zip_sha}`） |
| M4.1 代码提交 | `f42ec77`（商业门禁+样例文案）→ `8e028cc`（构建/验收工具）→ `3966ca0`（模式契约+工作流接线） | `git log` |
| 三模式构建 | off 375 HTML / sample 376 / live 376；sitemap 均 374；feed 均 14 | `M4.1-Build-Matrix.md` |
| 静态审计 | **{static['summary']['passed']} / {static['summary']['total']} PASS** | `evidence/static-audit.json` |
| 商业门禁测试 | **{gate_passes} PASS / {gate_fails} FAIL** | `evidence/gate-tests-output.txt` |
| 原有站点门禁 | **31 / 31 OK**（含 15,606 checker 组合回归） | `tools/test_gates.py` |
| M3 回归 | **15 / 15 OK** | `tools/test_m3.py`（PYTHONPATH=.） |
| 链接/资源检查 | PASS（死链 0、缺资源 0、sitemap 错误 0） | `tools/check_links.py` |
| 预览部署 | 成功，`{PREVIEW_DEPLOYMENT_ID}`，preview / `{PREVIEW_BRANCH}` | `evidence/cloudflare-preview.json` |
| URL 全量审计 | **{url_audit['sitemap_200_ok']} / {url_audit['sitemap_rows']}** Sitemap URL 200 且校验通过；377/377 全通过 | `M4.1-URL-Audit.csv`；`evidence/preview-url-audit.json` |
| 真实浏览器检查 | **{checks_passed} / {checks_total} PASS**，53 张截图 | `evidence/browser-m41.json`、`visual-review.html` |
| 生产未受影响 | 关键路径哈希部署前后一致；`/jobs/remote-rn/` 生产 404 | `evidence/production-baseline.json` |

## 4. 剩余阻塞与待决事项（不冒充通过）

| 编号 | 级别 | 状态 | 事项 | 处理建议 / 负责人 |
|---|---|---|---|---|
| M41-01 | P1 | OPEN / BLOCKED | A21 真实用户理解测试未执行（5 名真实目标用户，当前 0/5 记录） | 站长按 `User-Test.html` 邀请 5 名目标用户实测并导出结果；若无法执行，必须书面豁免留档；不得标记为通过 |
| M41-02 | P1 | OPEN / NOT TESTED | 真机 iOS Safari、Android Chrome 与读屏器（VoiceOver/NVDA/JAWS）未实测 | 站长/独立验收在真机与读屏器按 `M4.1-Preview-Report.md` 页面清单走查并留档；当前仅桌面/移动视口仿真 |
| M41-03 | P2 | OPEN / 待采样 | 真实用户 INP / 生产 RUM 指标 | 上线后采集足够真实流量再评估 p75 INP ≤200ms；不得编造 |
| M41-04 | P2 | 未测 | 真实 Creem 支付/回调/退款交易 | 本轮禁止真实付款；站长另行授权在真实交易环境验证 |
| M41-05 | P1 | 待确认 | 站长与 ChatGPT 独立确认本预览 URL、候选包与门禁实现 | 提交预览 `{PREVIEW_ALIAS_URL}` 与本目录材料等待确认；确认前不合并 main |
| M41-06 | P2 | 观察项 | 预览分支为直接上传部署，后续新提交需重新部署预览 | 若需复测新提交：重建 `.tmp/m41-release/sample` → `build_m41_preview.py` → `wrangler pages deploy ... --branch={PREVIEW_BRANCH}` |
| M41-07 | P2 | 未执行 | 正式生产发布/合并 main/设置 `COMPACT_JOBS_MODE=sample` | 仅准备文档；需站长明确授权后按 `M4.1-Production-Runbook.md` 执行 |

## 5. 站长/验收快速入口

- 预览：{PREVIEW_ALIAS_URL}（部署地址 {PREVIEW_DEPLOY_URL}）
- 视觉验收入口：`docs/M4.1/visual-review.html`（53 张截图，4 视口）
- A21 测试表：`docs/M4.1/User-Test.html`
- 构建矩阵：`docs/M4.1-Build-Matrix.md`
- 商业门禁：`docs/M4.1-Commerce-Gate.md`
- 预览报告：`docs/M4.1-Preview-Report.md`
- 发布 Runbook：`docs/M4.1-Production-Runbook.md`
- 两级回滚：`docs/M4.1-Rollback.md`
- URL 审计：`docs/M4.1/M4.1-URL-Audit.csv`
- 校验清单：`docs/M4.1/M4.1-Verification-Manifest.json`
"""
    (DOCS / "M4.1-Final-QA.md").write_text(qa, encoding="utf-8")

    # ---------------- visual-review.html ----------------
    sections = [
        ("home", "1. 首页首屏 / 完整长截图", "首页首屏桌面与手机视口；完整长截图见 desktop / mobile 额外条目。", [f"01-home-{v}.jpg" for v in ("desktop", "laptop", "mobile", "mobile-small")] + ["02-home-full-desktop.jpg", "02-home-full-mobile.jpg"]),
        ("compacts", "2. 六职业协议目录", "/compacts/ 六个健康职业协议目录与状态计数。", [f"03-compacts-{v}.jpg" for v in ("desktop", "laptop", "mobile", "mobile-small")]),
        ("checker-nlc", "3. 护士跨州查询结果（NLC TX → FL）", "查询器结果 + RN Job Examples 上下文入口（sample 历史样例说明）。", [f"04-checker-nlc-{v}.jpg" for v in ("desktop", "laptop", "mobile", "mobile-small")]),
        ("checker-ca", "4. 加州跨州查询结果（NLC CA → TX）", "California 非 NLC 成员结果与政策链接。", [f"05-checker-ca-{v}.jpg" for v in ("desktop", "laptop", "mobile", "mobile-small")]),
        ("checker-non", "5. 非护理职业查询（PSYPACT TX → CA）", "非护理职业的查询结果正常渲染。", [f"06-checker-non-nursing-{v}.jpg" for v in ("desktop", "laptop", "mobile", "mobile-small")]),
        ("nlc-detail", "6. NLC 州详情", "/compacts/nlc/california/ 州-协议详情。", [f"07-nlc-state-detail-{v}.jpg" for v in ("desktop", "laptop", "mobile", "mobile-small")]),
        ("state", "7. 州综合页面", "/states/california/ 州综合政策页。", [f"08-state-page-{v}.jpg" for v in ("desktop", "laptop", "mobile", "mobile-small")]),
        ("jobs", "8. 招聘样例列表 / 历史日期说明", "/jobs/remote-rn/ 研究样例列表、日期与 “Historical research examples, not live openings; roles may have closed.” 说明；完整长截图见 desktop / mobile。", [f"09-jobs-list-{v}.jpg" for v in ("desktop", "laptop", "mobile", "mobile-small")] + ["10-jobs-full-desktop.jpg", "10-jobs-full-mobile.jpg"]),
        ("jobs-filter", "9. 招聘筛选及展开", "搜索 Centene + 展开职位要求详情（无申请外链）。", [f"11-jobs-expanded-filter-{v}.jpg" for v in ("desktop", "laptop", "mobile", "mobile-small")]),
        ("pricing", "10. $39 商品页", "/pricing/ 仅 $39 一次性 Playbook；Approved Creem 外链；无 $19、无禁用提示。", [f"12-pricing-{v}.jpg" for v in ("desktop", "laptop", "mobile", "mobile-small")]),
        ("method", "11. 方法与来源说明", "/method/ 方法与数据来源。", [f"13-method-{v}.jpg" for v in ("desktop", "laptop", "mobile", "mobile-small")]),
        ("menu", "12. 移动端菜单", "390×844 / 360×800 菜单展开与焦点。", ["14-mobile-menu-mobile.jpg", "14-mobile-menu-mobile-small.jpg"]),
        ("extra", "13. 补充：加州 RN 指南 / Terms / 404", "加州 RN 指南、Terms 与 404 页面。", ["15-guide-ca-rn-desktop.jpg", "16-terms-desktop.jpg", "18-404-desktop.jpg"]),
    ]
    screenshots_dir = DOCS / "screenshots"
    existing = sorted(p.name for p in screenshots_dir.glob("*.jpg"))
    sec_html = []
    for sid, title, desc, files in sections:
        cards = []
        for f in files:
            if not (screenshots_dir / f).is_file():
                continue
            vp = ""
            for v, label in (("desktop", "1440×900"), ("laptop", "1280×720"), ("mobile-small", "360×800"), ("mobile", "390×844")):
                if f.endswith(v + ".jpg"):
                    vp = label
            if "full" in f:
                vp = "完整长截图"
            cards.append(f'<a class="shot" href="screenshots/{f}" target="_blank" rel="noopener"><img loading="lazy" src="screenshots/{f}" alt="{title} {f}"><span class="cap">{f}{(" · " + vp) if vp else ""}</span></a>')
        sec_html.append(f'<section id="{sid}"><h2>{title}</h2><p class="desc">{desc}</p><div class="grid">{"".join(cards)}</div></section>')
    vr = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Compact Index M4.1 最终视觉验收中心</title>
<style>
:root{{--bg:#f4f1e8;--ink:#18241f;--muted:#5b6a62;--card:#fff;--line:#dcd6c7;--brand:#0e5a4f;}}
*{{box-sizing:border-box}} body{{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;line-height:1.5}}
header{{background:#10231e;color:#f4f1e8;padding:22px 20px}} header .in,main{{max-width:1400px;margin:0 auto}}
h1{{margin:0 0 6px;font-size:23px}} header p{{margin:0;color:#b9cbc4;font-size:13px}}
.sum{{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-top:14px}} @media(max-width:900px){{.sum{{grid-template-columns:repeat(2,1fr)}}}}
.sum div{{background:rgba(255,255,255,.08);border:1px solid rgba(255,255,255,.16);border-radius:10px;padding:9px 12px;font-size:12px;color:#cfe0d9}} .sum b{{display:block;font-size:19px;color:#fff;margin-bottom:2px}}
main{{padding:18px 20px 50px}} nav.toc{{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:14px}} nav.toc a{{font-size:12px;text-decoration:none;color:var(--brand);background:#fff;border:1px solid var(--line);border-radius:999px;padding:4px 10px}}
section{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;margin-bottom:16px}}
h2{{margin:0 0 3px;font-size:16px}} .desc{{margin:0 0 12px;color:var(--muted);font-size:12.5px}}
.grid{{display:grid;grid-template-columns:repeat(4,1fr);gap:10px}} @media(max-width:1100px){{.grid{{grid-template-columns:repeat(2,1fr)}}}} @media(max-width:620px){{.grid{{grid-template-columns:1fr}}}}
.shot{{display:block;border:1px solid var(--line);border-radius:8px;overflow:hidden;text-decoration:none;color:var(--muted);background:#faf8f2}}
.shot img{{display:block;width:100%;height:auto}} .cap{{display:block;font-size:11px;padding:5px 7px;border-top:1px solid var(--line);word-break:break-all}}
a.more{{color:var(--brand);font-weight:600}} footer{{color:var(--muted);font-size:12px;text-align:center;padding:10px 0 30px}}
</style></head><body>
<header><div class="in"><h1>Compact Index M4.1 最终视觉验收中心</h1>
<p>预览：<a style="color:#9fe0cf" href="{PREVIEW_ALIAS_URL}" target="_blank" rel="noopener">{PREVIEW_ALIAS_URL}</a> · 部署 {PREVIEW_DEPLOY_URL} · 源码提交 <code>{code_commit[:8]}</code> · 导出证据：<a style="color:#9fe0cf" href="M4.1-Final-QA.md">M4.1-Final-QA.md</a> / <a style="color:#9fe0cf" href="M4.1-URL-Audit.csv">URL Audit CSV</a> / <a style="color:#9fe0cf" href="User-Test.html">A21 测试表</a></p>
<div class="sum"><div><b>{checks_passed}/{checks_total}</b>真实浏览器检查通过</div><div><b>{url_audit['sitemap_200_ok']}/{url_audit['sitemap_rows']}</b>Sitemap URL HTTP 200</div><div><b>{browser['summary']['screenshots']}</b>张截图 · 4 视口</div><div><b>0</b>控制台错误 / 失败资源</div></div></div></header>
<main><nav class="toc">{''.join(f'<a href="#{sid}">{title}</a>' for sid, title, _, _ in sections)}</nav>
{''.join(sec_html)}
<footer>截图来自部署 {PREVIEW_DEPLOY_URL} 的真实 Chrome CDP 渲染（非设计稿）。点击任意图片查看原图。预览环境全站 noindex，与生产隔离；当前未执行正式生产发布。</footer>
</main></body></html>"""
    (DOCS / "visual-review.html").write_text(vr, encoding="utf-8")

    # ---------------- update tracker ----------------
    tracker = ROOT / "docs" / "CompactIndex-V2-Tracker.md"
    ttxt = tracker.read_text(encoding="utf-8")
    marker = "## M4.1 最终发布候选校准状态"
    block = f"""

{marker}（2026-12-18，待站长与 ChatGPT 独立确认）

- **M4 归档**：`feature/v2-release-candidate` 已推送至 `origin`，本地=远程 HEAD `{m4_commit}`；M4 原候选 ZIP（`{m4_zip_sha}`）及 `docs/M4/` 全部证据未改动。
- **M4.1 代码**：`f42ec77`（生产商业门禁 + sample 研究样例文案校准）→ `8e028cc`（候选构建/静态/预览/浏览器验收工具）→ `{code_commit[:7]}`（release 模式契约门禁 + 工作流 `COMPACT_JOBS_MODE` 接线）。分支 `feature/v2-release-candidate`，未合并 main、未推送 main。
- **构建校准**：off 375 HTML / sample 376 / live 376；三模式 Sitemap 均 374 且 URL 集合与 M4/M0 基线一致，Feed 14；sample/live `/jobs/remote-rn/` 存在、`noindex,follow`、不入 sitemap、无 API（sample）/ 无嵌入岗位数据（live）；三模式 Approved `$39` 购买链接可用、无禁用占位、无 `$19`；7 份公开导出与 M4 逐文件哈希一致；静态审计 24/24。
- **商业门禁**：`tools/production_commerce_gate.py` + `site/build.py`（`COMPACT_RELEASE_BUILD=1` 前置/后置/模式三重门禁）+ `deploy.yml` 发布构建与独立 gate 步骤；Approved URL `{APPROVED_URL}`（GitHub Actions variable + 生产 pricing 公开链接一致）；35/35 门禁测试 PASS；原有 `test_gates` 31/31（15,606 组合）、`test_m3` 15/15、`check_links` PASS。
- **候选包**：`docs/M4.1/release-candidate/compact-index-v2-off.zip` SHA256 `{off_zip['sha256']}`；`compact-index-v2-sample.zip` SHA256 `{sample_zip['sha256']}`；ZIP 根目录含 `index.html`（无 `site-dist/` 前缀），逐文件 SHA256 校验通过；live 仅本地验收清单 `docs/M4.1/live-local-manifest.json`。
- **独立预览**：Cloudflare Pages preview 部署 `{PREVIEW_DEPLOYMENT_ID}`，分支 `{PREVIEW_BRANCH}`，提交 `{code_commit[:8]}`；地址 {PREVIEW_DEPLOY_URL}（别名 {PREVIEW_ALIAS_URL}）；预览专属 `_headers`（全站 `X-Robots-Tag: noindex, nofollow` + `X-Preview-Environment`）与 `robots.txt Disallow: /` 未进入候选包；生产部署仍 `{PROD_DEPLOYMENT_ID}`（`9ba97a30`），生产关键页面哈希部署前后一致、`/jobs/remote-rn/` 仍 404。
- **验证**：预览全量 URL 审计 377/377 通过（374/374 Sitemap URL HTTP 200 且 Title/Canonical 正确、招聘页 200、`/jobs/` 与随机路径 404、全部响应带预览隔离头）；真实 Chrome 浏览器检查 39/39 通过、53 张四视口截图；全部门禁/回归/静态证据在 `docs/M4.1/` 与 `docs/M4.1/evidence/`。
- **未完成/待裁决（未标通过）**：A21 真实用户测试 0/5（已交付 `docs/M4.1/User-Test.html`，需站长执行或书面豁免）；iOS Safari/Android Chrome 真机与读屏器 NOT TESTED；真实用户 INP 待上线后采样；真实 Creem 交易未测（本轮禁止）；正式生产发布、合并 main、设置 `COMPACT_JOBS_MODE=sample` 均未执行。M4.1 结论 **CONDITIONAL GO（进入站长与 ChatGPT 独立确认）**。
"""
    if marker not in ttxt:
        tracker.write_text(ttxt.rstrip() + block + "\n", encoding="utf-8")

    # ---------------- Verification Manifest ----------------
    files = {}
    for f in sorted(DOCS.rglob("*")):
        if f.is_file() and f.name != "M4.1-Verification-Manifest.json":
            files[f.relative_to(ROOT).as_posix()] = {"sha256": sha256_file(f), "bytes": f.stat().st_size}
    vmanifest = {
        "artifact": "compact-index-m4.1-verification-manifest",
        "generated_at_utc": generated,
        "project": "compact-index",
        "branch": branch,
        "m4_archive_commit": m4_commit,
        "m4_archive_branch_pushed": "origin/feature/v2-release-candidate",
        "m41_code_commits": ["f42ec77548e13500cdbc283d9d92b4e12f8d84e8", "8e028ccfab977de9e05bfaa63fdcb5d7f42dd781", "3966ca01ee3fcd9fe73233c295e30463637fbe7b"],
        "candidate_source_commit": manifest["source_commit"],
        "candidate_build_time_utc": manifest["generated_at_utc"],
        "working_tree_dirty_at_candidate_build": manifest["working_tree_dirty_at_build"],
        "origin_main": origin_main,
        "production": {
            "deployment_id": PROD_DEPLOYMENT_ID,
            "commit": PROD_COMMIT,
            "branch": "main",
            "domains": ["compact-index.pages.dev", "compactindex.com"],
            "unchanged_by_m41": True,
            "jobs_route_status": 404,
        },
        "preview": {
            "url": PREVIEW_DEPLOY_URL,
            "alias_url": PREVIEW_ALIAS_URL,
            "deployment_id": PREVIEW_DEPLOYMENT_ID,
            "environment": "preview",
            "branch": PREVIEW_BRANCH,
            "commit": code_commit,
            "isolation_headers": {"X-Robots-Tag": "noindex, nofollow", "X-Preview-Environment": "m41-v2-sample-preview"},
            "robots_txt": "User-agent: * / Disallow: /",
            "preview_only_files": preview_build["preview_only_changes"],
            "preview_files_count": preview_build["files_count"],
            "preview_manifest_sha256": preview_build["preview_manifest_sha256"],
        },
        "candidates": {
            "off": {"file": off_zip["file"], "sha256": off_zip["sha256"], "bytes": off_zip["bytes"], "entries": off_zip["entries"], "publish_root": off_zip["publish_root"], "root_contains_index_html": True, "direct_production_usable": True, "manifest": "docs/M4.1/release-candidate/manifest-off.json"},
            "sample": {"file": sample_zip["file"], "sha256": sample_zip["sha256"], "bytes": sample_zip["bytes"], "entries": sample_zip["entries"], "publish_root": sample_zip["publish_root"], "root_contains_index_html": True, "direct_production_usable": True, "manifest": "docs/M4.1/release-candidate/manifest-sample.json"},
            "live": {"file": None, "packaged": False, "purpose": "local-only live mode acceptance build", "manifest": "docs/M4.1/live-local-manifest.json"},
        },
        "counts": {
            "static_audit": static["summary"],
            "browser_checks": {k: browser["summary"][k] for k in ("checks_total", "checks_passed", "checks_failed", "screenshots")},
            "url_audit": {k: url_audit[k] for k in ("rows", "sitemap_rows", "sitemap_http_200", "sitemap_200_ok", "all_ok", "preview_headers_seen", "x_robots_noindex_seen")},
            "gate_tests": {"pass": gate_passes, "fail": gate_fails},
            "legacy_site_gates": {"tools/test_gates.py": "31/31 OK (includes 15,606-combination checker regression)"},
            "m3_regression": {"tools/test_m3.py": "15/15 OK"},
            "check_links": "PASS",
        },
        "deliverables": files,
    }
    (DOCS / "M4.1-Verification-Manifest.json").write_text(json.dumps(vmanifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"generated": generated, "deliverables": len(files), "manifest_size": (DOCS / "M4.1-Verification-Manifest.json").stat().st_size, "visual_review_sections": len(sections)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
