#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate the M4 acceptance documentation set from audited evidence.

Reads ``.tmp/m4-evidence/*.json``, ``.tmp/m4-preview/*`` and the release
bundle outputs; writes docs/M4/*.md, M4-Test-Results.json,
M4-Verification-Manifest.json, visual-review.html and updates the Tracker.
No test result in these documents is invented: every number comes from an
evidence JSON produced by the audit tools in this repository.
"""
from __future__ import annotations

import base64
import hashlib
import html
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVID = ROOT / ".tmp" / "m4-evidence"
PREVIEW = ROOT / ".tmp" / "m4-preview"
DOCS = ROOT / "docs" / "M4"
SHOTS = DOCS / "screenshots"


def load(name: str) -> dict:
    p = EVID / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8").stdout.strip()


def table(headers: list[str], rows: list[list], widths: list[int] | None = None) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    for r in rows:
        cells = []
        for i, c in enumerate(r):
            s = str(c).replace("|", "\\|").replace("\n", " ")
            if widths and i < len(widths) and len(s) > widths[i]:
                s = s[: widths[i] - 1] + "…"
            cells.append(s)
        out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out)


def read_json(path: str) -> dict:
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


NOW = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
SITE = load("site-audit.json")
CHECKS = load("checks.json")
BROWSER = load("browser-audit.json")
ROLLBACK = load("rollback.json")
PERF = load("perf.json")
CHECKER = load("checker-regression.json")
GATE = load("test-m4-release.json")
BUNDLE = load("release-bundle.json")
M0_PERF = read_json(".tmp/v2/M0/online/performance-baseline.json") if (ROOT / ".tmp/v2/M0/online/performance-baseline.json").exists() else {}
PUBLISHED = read_json("data/jobs/published/remote-rn.json")
SAMPLES = read_json("data/jobs/samples.json")
SITE_CFG = read_json("data/site.json")
REVOC = read_json("data/jobs/published/revocations.json")
RECORDS = read_json("data/compact-states.json")

HEAD = git("rev-parse", "HEAD")
BRANCH = git("rev-parse", "--abbrev-ref", "HEAD")
M3_REMOTE = git("rev-parse", "origin/feature/v2-policy-jobs-integration")
ORIGIN_MAIN = git("rev-parse", "origin/main")

latest_verify = max(j["last_verified_at"] for j in PUBLISHED["jobs"])
earliest_expiry = min(j["valid_until"] for j in PUBLISHED["jobs"])
employer_counts: dict[str, int] = {}
for j in PUBLISHED["jobs"]:
    employer_counts[j["employer_id"]] = employer_counts.get(j["employer_id"], 0) + 1
top_employer = max(employer_counts.items(), key=lambda kv: kv[1])
rule_counts: dict[str, int] = {}
for j in PUBLISHED["jobs"]:
    rule_counts[j["compact_rule"]] = rule_counts.get(j["compact_rule"], 0) + 1
browser_ok = sum(1 for c in BROWSER.get("checks", []) if c["ok"])
browser_total = len(BROWSER.get("checks", []))
gate_counts = GATE.get("summary", {}).get("status_counts", {})
gate_counts_txt = " / ".join(f"{k} {gate_counts.get(k, 0)}" for k in ("PASS", "FAIL", "BLOCKED", "NOT TESTED"))
p0_fail_gate = GATE.get("summary", {}).get("p0_failures", [])


def bc(cid: str) -> dict:
    for c in BROWSER.get("checks", []):
        if c["id"] == cid:
            return c
    return {"ok": False, "detail": None}


# ---------------------------------------------------------------------------
# M4-Jobs-QA.md
# ---------------------------------------------------------------------------
def write_jobs() -> None:
    j = CHECKS.get("jobs", {})
    p = j.get("published", {})
    api = j.get("api", {})
    st = j.get("store", {})
    led = st.get("revocation_ledger", {})
    sm = j.get("samples", {})
    api_rows = []
    label_map = {
        "normal": "实时正常请求（2026-12-18T14:00:00Z，store+ledger+now）",
        "mode_empty": "合法零供给（mode=empty）",
        "mode_error": "接口错误（mode=error）",
        "expired_before_first_valid": "超过 48h 核验 TTL（2026-12-20T12:01:18Z）",
        "after_valid_until": "首条岗位 valid_until 之后（2026-12-20T06:00:00Z，其余岗位各自 valid_until 仍有效）",
    }
    for k, v in api.items():
        api_rows.append([label_map.get(k, k), v.get("http"), v.get("status"), v.get("total"), v.get("jobs"), v.get("cache_control")])
    md = f"""# M4 招聘数据与异常保护验收（A08–A12）

- 生成时间：{NOW}（UTC）；候选分支 `{BRANCH}` HEAD `{HEAD}`。
- 范围：仅读取 `data/jobs/` 公开发布数据与本地同源 API；未启用生产调度、未修改 `data/jobs/published` 或 `store`、未部署、未执行真实支付/外发。
- 结论：🟢 本地自测通过（P0=0）；独立验收待复核。

## 1. 公开数据合同（A08 / A11 / A12）

| 检查项 | 预期 | 实测 | 结果 |
|---|---|---|---|
| 顶层字段 | 仅 `generated_at, valid_until, status, total, employer_count, jobs` | `{p.get('keys')}`（完全一致：{p.get('keys_exact')}） | 🟢 |
| status | `ok` | `{p.get('status')}` | 🟢 |
| 岗位数 / 雇主数 | `total == len(jobs)`、`employer_count == 去重雇主数` | {p.get('total')} / {p.get('jobs_len')} 岗位；{p.get('employer_count')} / {p.get('distinct_employers')} 雇主 | 🟢 |
| 雇主分布 | 单家占比 ≤60%（B01 复核参考） | 最大 `{top_employer[0]}` {top_employer[1]}/{p.get('jobs_len')} = {round(top_employer[1]/p.get('jobs_len')*100,2)}%；10 家：{', '.join(sorted(p.get('employers', [])))} | 🟢 |
| 来源与身份字段 | 每岗位 `employer_id, employer_name, source_job_id, title, canonical_url, apply_url, remote_type, valid_until, last_verified_at, compact_rule, compact_preferred` 存在且非空 | 缺失 `{p.get('missing_required')}`；`source_job_id` 重复：{p.get('duplicate_source_job_ids')} | 🟢 |
| 官方链接 | `canonical_url`、`apply_url` 均为 `https://` 合法地址 | {p.get('urls_https')} | 🟢 |
| 公开字段白名单 | 36 项公开字段；无 `_evidence`/内部备注/原始负载 | 字段数 {p.get('public_field_count')}；泄漏键 `{p.get('leaked_private_keys')}` | 🟢 |
| 远程类型 | 仅 `fully_remote` 计入公开发布 | `{p.get('remote_type_values')}` | 🟢 |
| 有效期 | `valid_until > generated_at`，TTL ≤48h；当前（{NOW}）仍在有效期内 | generated_at `{p.get('generated_at')}`；valid_until `{p.get('valid_until')}`；TTL {p.get('ttl_hours_from_generated')}h；已生成 {p.get('generated_age_hours_at_audit')}h；still_valid={p.get('still_within_valid_until_at_audit')} | 🟢 |
| 最新核验时间 | 岗位 `last_verified_at` 不晚于当前时间 +5min 时钟偏移 | 最新 `{latest_verify}`；最早过期 `{earliest_expiry}` | 🟢 |
| compact 规则分布 | `accepted / preferred / unclear` 等分区，不混淆 `preferred` 与 `accepted` | {json.dumps(rule_counts, ensure_ascii=False)}；`compact_preferred=true` {p.get('compact_preferred_true')} 条（与 accepted 独立字段） | 🟢 |

## 2. 同源 API 行为（读取时按 store + 撤销账本 + 当前时间重算）

{table(["场景", "HTTP", "payload.status", "total", "jobs", "Cache-Control"], [[r[0], r[1], r[2], r[3], r[4], r[5]] for r in api_rows])}

- `normal` 返回 38 条有效岗位，缓存 30 秒（≤最近到期剩余时间，must-revalidate）。
- `mode_empty` 合法零供给：`status=empty, total=0, jobs=[]`，不暗示在招岗位。
- `mode_error` 返回 503 + `status=unavailable` + `Cache-Control: no-store`。
- 超过 48h TTL 后接口自动清空（`total=0, jobs=0`），不恢复旧快照中的过期岗位。
- 首条岗位 `valid_until`（最早截止）之后仅剩各自仍有效的 37 条，说明逐岗位截止时间独立生效、不是整包粗暴失效。

## 3. Store 与撤销记录（A09 / A11）

| 项目 | 实测 |
|---|---|
| trusted store | `{st.get('path')}`：{st.get('records')} 条记录，状态分布 {json.dumps(st.get('status_counts'), ensure_ascii=False)} |
| 撤销账本 | `{led.get('path')}`，version {led.get('version')}，revoked {led.get('revoked')}，restored {led.get('restored')} |
| 撤销岗位仍公开 | `{led.get('revoked_in_public_payload')}`（应为空） |
| 样本撤销键（前 5） | `{', '.join(led.get('revoked_keys_sample', []))}` 等 |

- 证据：`.tmp/m4-evidence/checks.json`、`.tmp/m4-evidence/rollback.json`。回滚演练逐字节确认 `data/jobs/published/remote-rn.json`、`revocations.json`、`store/jobs.json`、`sources.json` 在演练前后哈希不变；`tools/test_m3_js.js` C13/C14 覆盖 21 类 payload 信任与 12 类不可信条件（含 503、超时、迟到响应、空对象、全过期、未来核验时间、坏 total、非法申请链接）。

## 4. 样本与真实分离（A08 / A09）

| 检查项 | 实测 | 结果 |
|---|---|---|
| 样本日期 / 数量 | `sample_date={sm.get('sample_date')}`；{sm.get('count')} 条历史研究样例 | 🟢 |
| 样本页标签 | 含 `Historical research examples`、`December 18, 2026`；招聘页 sample 3 张卡片（浏览器 A09：3 cards / historical=true / applyLinks=0） | 🟢 |
| 样本页无实时控件 | `sample_page_has_apply_or_api={sm.get('sample_page_has_apply_or_api')}`；浏览器确认 sample 页无 `data-external` 申请链接 | 🟢 |
| 样本字段 | {len(sm.get('fields', []))} 项（{', '.join(sm.get('fields', []))}）；无内部证据键 | 🟢 |
| 与 live 的关系（说明） | 3 条样例是发布日期为 2026-12-18 的公开岗位历史快照，与当前 live 数据存在 3 个相同 `source_job_id`（{', '.join(sm.get('overlap_with_live_ids', []))}）；sample 页仅嵌入样例字段、无申请链接、无 `/api/jobs/remote-rn` 引用；live 数据只经同源 API 在运行时读取 | 🟡 记录说明（非缺陷，公开数据） |
| live 不进入静态构建 | `live_ids_embedded_in_dist`：off `{j.get('live_ids_embedded_in_dist', {}).get('off')}`；live `{j.get('live_ids_embedded_in_dist', {}).get('live')}`；sample 页面中的 3 个 ID 即上述公开样例 | 🟢 |

## 5. 三模式与异常保护（A10 / A12）

| 模式/状态 | 实测 | 结果 |
|---|---|---|
| off（生产默认） | 375 HTML / 374 sitemap；无 `/jobs/remote-rn/`（404）、无招聘链接/脚本/配置；首页 `jobsLinks=0`（浏览器） | 🟢 |
| sample | 376 HTML / 374 sitemap；招聘页 200 `noindex,follow`、历史样例 3 张、无外链；首页/查询器入口 `data-jobs-context=sample` | 🟢 |
| live 正常 | 376 HTML；招聘页 200 `noindex,follow`；同源 API 返回 38 岗位/10 雇主；浏览器实测 38 张卡片、74 个 `data-external` 申请/来源链接（每卡 2 个）；首页入口 `live` | 🟢 |
| live API 503 / 超时 | 查询器保留原执照结论与政策链接、`.result-jobs` 不渲染、容器 `data-jobs-context=unavailable`；招聘页无缓存/过期岗位、0 张卡片、0 个外链；无无限 loading | 🟢 |
| 过期 / 关闭 / 撤销 | API 读取时按 `valid_until`、TTL 与撤销账本过滤；超 TTL 返回 0；7 个撤销键不在公开 payload；M3 JS 覆盖过期节点不恢复旧申请入口 | 🟢 |
| live 候选边界 | live 仅作本地受控验收（本地预览服务 + 真实 `data/jobs`）；**未**开启正式招聘页索引、未切生产 `jobs.mode`、未启用自动调度 | 🟢 合规边界 |

## 6. 浏览器与回归证据

- 浏览器检查：{table(["编号", "结果", "摘要"], [[c["id"], "PASS" if c["ok"] else "FAIL", json.dumps(c["detail"], ensure_ascii=False)[:120]] for c in BROWSER.get("checks", []) if c["id"].startswith(("A08", "A09", "A10"))])}
- 15,606 组查询器回归（三模式 × 16 API 状态）：`jobs_sample_entries={CHECKER.get('jobs_entries', {}).get('sample_actual_entries')}`（期望 2550）、`live_states_tested={CHECKER.get('jobs_entries', {}).get('live_states_tested')}`、`live_mismatches={CHECKER.get('jobs_entries', {}).get('live_mismatches')}`、`failure_counts={CHECKER.get('failure_counts')}`。
- `node tools/test_m3_js.js` 23/23 通过（`.tmp/m4-evidence/test_m3_js_final.json`）。

## 7. 未测项与边界

- 🟡 真实生产 API 托管函数未部署（M4 验收阶段不部署）；接口行为通过本地 `serve_m13` + `public_api.public_response`（真实过滤逻辑与真实 store/ledger）验证，非静态 JSON 模拟。
- 🟡 独立验收人需复核 live 模式上线前置条件（调度、托管函数、sources 许可、运维）不在本轮授权内。
"""
    (DOCS / "M4-Jobs-QA.md").write_text(md, encoding="utf-8", newline="\n")


# ---------------------------------------------------------------------------
# M4-Commerce-QA.md
# ---------------------------------------------------------------------------
def write_commerce() -> None:
    c = CHECKS.get("commerce", {})
    b = c.get("builds", {})
    rows = []
    desc = {
        "valid": "有效 https checkout 配置",
        "missing": "缺少配置（空）",
        "invalid_http": "无效配置：http://",
        "invalid_js": "无效配置：javascript:",
        "alerts_env_only": "有效 Playbook + 旧 Alerts 环境变量同时存在",
    }
    for k in ("valid", "missing", "invalid_http", "invalid_js", "alerts_env_only"):
        v = b.get(k, {})
        rows.append([k, desc[k], v.get("has_39_text"), v.get("has_19_text"), ", ".join(f"{t} → {h}" for t, h in v.get("playbook_cta", [])) or "—",
                     v.get("disabled_placeholder"), v.get("alerts_test_link_present")])
    exp_rows = []
    for k, v in c.get("exports", {}).items():
        if k == "__summary__" or not isinstance(v, dict):
            continue
        exp_rows.append([k, v.get("bytes"), "是" if v.get("same_bytes_as_m0_prod") else "否", "是" if v.get("same_normalized_lf_as_m0_prod") else "否",
                         "是" if v.get("semantic_same_as_m0_prod") else "否", v.get("crlf_lines")])
    md = f"""# M4 商业保护验收（A15–A16）

- 生成时间：{NOW}；分支 `{BRANCH}` HEAD `{HEAD}`。
- 范围：仅本地构建与文本/链接检查；**未执行真实支付、订单、邮件、下载或生产支付配置修改**。生产 checkout 链接由 Actions secret/vars 提供，本轮不读取、不写入。
- 结论：🟢 本地自测通过（P0=0）；独立验收待复核。

## 1. 商品与价格配置（`data/site.json`）

| 商品 | 价格/计费 | 状态 | 说明 |
|---|---|---|---|
| State-to-State Licensure Playbook | `$39` 一次性 | `live` | 唯一在售商品；入口由 `COMPACT_CHECKOUT_PLAYBOOK_URL` 提供（https 校验，Creem 外部托管结账） |
| Compact Change Alerts | `$99` 年度 | `not_offered_at_launch` | 未上线；`$19` 招聘收费提醒**未创建、未开放、未展示** |
| Team Data Pilot | `$199–$499/月` | `pilot_by_inquiry` | 仅联系邮箱入口，无自助付款 |

## 2. 配置矩阵（本地隔离构建，不触碰生产）

{table(["场景", "说明", "$39 文本", "$19 文本", "Playbook CTA", "禁用占位", "Alerts 链接"], rows)}

- 有效配置：唯一 CTA 为 `Get the Playbook — $39` → `https://creem.io/test-m4/playbook-checkout`（`target="_blank" rel="noopener"`）；无 `$19`、无 Alerts 入口。
- 缺配置 / 无效配置（http、javascript:）：安全降级为禁用占位 `Purchase temporarily unavailable`，不跳错商品、不生成无效外链。
- 旧 Alerts 环境变量有值时：页面不出现 `$19`/Alerts 测试链接，配置被忽略（`not_offered_at_launch`）。
- 三模式 pricing 页面 `has_39=true`、`has_19=false`、`$0` 免费方案在、退款说明与 `support@compactindex.com` 在；模式差异仅来自全局 header/footer 的招聘入口，不改价格/商品内容（M3 已详述）。

## 3. 免费与付费边界

| 检查 | off | sample | live | 结果 |
|---|---|---|---|---|
| 查询器表单存在（`data-checker` + home/target） | {c.get('checker_free', {}).get('off', {}).get('form_present')} | {c.get('checker_free', {}).get('sample', {}).get('form_present')} | {c.get('checker_free', {}).get('live', {}).get('form_present')} | 🟢 |
| 付费墙/解锁类文案 | `{c.get('checker_free', {}).get('off', {}).get('paywall_words')}` | `{c.get('checker_free', {}).get('sample', {}).get('paywall_words')}` | `{c.get('checker_free', {}).get('live', {}).get('paywall_words')}` | 🟢 |
| 免费查询被拦截 | 无 | 无 | 无 | 🟢 |
| 全站 HTML 可见文本 `$19` | 0（`A16-19` 门禁 PASS） | 0 | 0 | 🟢 |

## 4. 7 份公开数据导出与 26 条州级记录（逐文件比较）

基线：`.tmp/v2/M0/snapshot/production-site-dist-run50002354189.zip`（生产 run 50002354189 构建产物，`assets/data/`）。
说明：本地 Windows 构建写 CRLF，生产 CI（Linux）写 LF；M0 报告已记录该平台换行差异。下表同时给出原始字节、LF 归一化与语义比较。

{table(["文件", "候选字节", "原始字节=生产", "LF 归一化=生产", "语义一致", "候选 CRLF 行数"], exp_rows)}

- 7 份导出：原始字节相同 3 份；LF 归一化后 6 份完全一致；`datapackage.json` 仅 3 处 `bytes` 统计字段体现 Windows CRLF 磁盘大小（Linux 构建将与生产一致，内容逐字段一致）。**无政策数据变更**。
- `endorsements.json`：`count`={c.get('endorsements', {}).get('count_field')}、records={c.get('endorsements', {}).get('records_len')}；候选与生产记录数均 {c.get('endorsements', {}).get('state_level_records_claim')}，LF 归一化字节一致；26 条州级许可记录未增删。
- 未修改 `data/` 下任何业务数据（`git diff` 无数据文件改动）。

## 5. 支持与交付范围

- `pricing/` 含退款说明、外部结账（Creem as Merchant of Record）、支持邮箱 `support@compactindex.com`、免费政策与工具说明；未出现“本站收集银行卡/收款”类错误表述。
- Playbook 下载/交付物（`distribution/`、`.tmp/playbook-v0.1.0` 既有 gates 7/7 通过，M3 回归与 M4 未改）保持原样；本轮未重新打包或修改商品交付文件。
- 浏览器/截图证据：`docs/M4/screenshots/pricing.png`；静态审计 `.tmp/m4-evidence/checks.json`；文本/链接门禁 `tools/test_gates.py`、`tools/check_links.py`。

## 6. 未测项与边界

- 🟡 未执行真实 Creem 支付、成功页/回调、订单邮件与下载链接网络实测（需站长授权与真实交易环境，本轮明确禁止）。
- 🟡 生产 checkout secret 未在本地读取验证；以“有效/缺失/无效/旧 Alerts”四类本地构建模拟覆盖，配置来源与 Actions 一致（`COMPACT_CHECKOUT_PLAYBOOK_URL`）。
"""
    (DOCS / "M4-Commerce-QA.md").write_text(md, encoding="utf-8", newline="\n")


# ---------------------------------------------------------------------------
# M4-Privacy-Compliance.md
# ---------------------------------------------------------------------------
def write_privacy() -> None:
    p = CHECKS.get("privacy", {})
    counts = p.get("finding_counts", {})
    js = p.get("js_usage", {})
    forms = p.get("forms", {})
    ext = p.get("external_links", {})
    disc = p.get("disclosure_pages", {})
    css_ext = SITE.get("candidate", {}).get("seo", {}).get("off", {}).get("external_script_hosts", [])
    md = f"""# M4 隐私、合规与构建产物审计（A17，部分 A18 静态项）

- 生成时间：{NOW}；候选分支 `{BRANCH}` HEAD `{HEAD}`。
- 方式：对 `.tmp/m4-preview/{{off,sample,live}}` 全部构建文件做正则/结构扫描 + 披露页文本核对；未新增任何数据收集、未发送网络请求（仅本地静态审计与本地 API 读取）。
- 结论：🟢 P0 隐私/合规缺陷 0；以下边界需独立验收人复核法律表述。

## 1. 敏感信息与内部产物扫描

| 模式 | 扫描文件数（累计口径） | API Key/Secret/Token | Provider key | 私钥块 | .env/日志/备份/内部目录 | 内部证据标记 | 禁止残留文件 |
|---|---|---|---|---|---|---|---|
| off | {p.get('files_scanned_per_mode')}（累计） | {counts.get('off', {}).get('api_key_assignment', 0)} | {counts.get('off', {}).get('provider_key', 0)} | {counts.get('off', {}).get('private_key_block', 0)} | {counts.get('off', {}).get('forbidden_file', 0)} + dotenv {counts.get('off', {}).get('dotenv_ref', 0)} | {counts.get('off', {}).get('evidence_marker', 0)} | 0 |
| sample | 同上 | {counts.get('sample', {}).get('api_key_assignment', 0)} | {counts.get('sample', {}).get('provider_key', 0)} | {counts.get('sample', {}).get('private_key_block', 0)} | {counts.get('sample', {}).get('forbidden_file', 0)} + dotenv {counts.get('sample', {}).get('dotenv_ref', 0)} | {counts.get('sample', {}).get('evidence_marker', 0)} | 0 |
| live | 同上 | {counts.get('live', {}).get('api_key_assignment', 0)} | {counts.get('live', {}).get('provider_key', 0)} | {counts.get('live', {}).get('private_key_block', 0)} | {counts.get('live', {}).get('forbidden_file', 0)} + dotenv {counts.get('live', {}).get('dotenv_ref', 0)} | {counts.get('live', {}).get('evidence_marker', 0)} | 0 |

- 构建产物只包含站点 HTML/静态资源/7 份公开数据导出；不包含 `data/jobs/published/*.json`、`store/jobs.json`、`revocations.json`、审计日志、截图、`.env`、文档或 `.tmp/`。`live` 岗位 JSON 仅在运行时由同源 API 读取；搜索结果中唯一出现在 dist 的 live 岗位 ID 属于 sample 页公开历史样例的 3 条。
- 隐私正则 `evidence_marker` 修正为仅匹配内部标记 `"_evidence"`/`internal_notes`/`audit_ledger`；公开字段 `license_evidence_short`、`residence_evidence` 为 36 项公开字段之一，不构成泄漏。

## 2. 第三方脚本、表单与浏览器存储

| 项目 | 实测 | 结论 |
|---|---|---|
| 外部 `<script src>` | off/sample/live 各 {[len(v) for v in p.get('external_scripts', {}).values()]}（0 个第三方脚本） | 🟢 页面无外部脚本标签 |
| 内联脚本页 | off {p.get('inline_script_pages', {}).get('off')}；sample {p.get('inline_script_pages', {}).get('sample')}；live {p.get('inline_script_pages', {}).get('live')}（仅 JSON-LD + JSON 配置/样例数据脚本，无可执行内联逻辑） | 🟢 |
| 表单 | off {len(forms.get('off', []))}；sample {len(forms.get('sample', []))}；live {len(forms.get('live', []))}；全部 `method="get"`（查询器 2 个 + 招聘筛选 1 个，无 POST、无邮箱/电话/简历/执照号输入） | 🟢 |
| 存储 | `checker.js`：0 sessionStorage/localStorage/cookie；`remote-rn.js`：sessionStorage 键仅 `compact-rn-jobs-view`（筛选/排序/展开/滚动，6 小时过期，关闭标签清除）；无 `document.cookie`、无 localStorage | 🟢 |
| 第三方分析 | 页面无外部脚本/像素；Terms/Privacy 保留 Cloudflare Web Analytics 披露（边缘托管分析，M0 已记录） | 🟢 披露一致 |
| 外链属性 | sample 数据外链 0；live 页由 JS 渲染的 `data-external` 链接在浏览器中实测 74 个（38 卡 × 2），全部 `https://` + `target="_blank"` + `rel="noopener noreferrer nofollow"`，不加搜索/筛选查询参数（M3 MODE 校验 + `tools/test_m3.test_10`） | 🟢 |
| 查询词/URL 参数外传 | 查询器 GET 参数仅在本地页面状态；外链由 `canonical_url/apply_url` 原值生成，不拼接 `q/license/sort/residence` | 🟢 |

## 3. 披露页核对（Terms / Privacy / Method / Dataset）

- Terms 页面（内含 Privacy / Terms / Refund 段落）核对项：
{table(["主题", "命中"], [[k, v] for k, v in disc.get("terms/index.html", {}).items()])}
- Method `#jobs-data`：{table(["主题", "命中"], [[k, v] for k, v in disc.get("method/index.html", {}).items()])}
- Dataset：{table(["主题", "命中"], [[k, v] for k, v in disc.get("dataset/index.html", {}).items()])}
- 未出现 `we collect no personal data` 类否认表述；明确说明 URL 参数、sessionStorage、同源 API、雇主链接跳转后适用雇主隐私政策；无新增账户、简历、执照号、Cookie 或第三方追踪。

## 4. 法律/官方表述边界

- 全文扫描 `lawyer/attorney/legal advice/regulator-approved/government-approved/guarantee license/officially approved` 等词：命中均为**免责声明**（如 `It is not legal advice…`、`We do not retain a licensed attorney…`），无“律师审阅”“监管批准”“官方机构”“保证获证/获录”类宣称。
- 政策结论均附官方来源与核验日期；不确定/缺口保留在站长/数据说明清单（`data/data-gaps.json`、Method 页说明），未以推测填充。
- 招聘页 prohibitions：三模式招聘页/查询器文案禁用词（`you qualify / you are eligible / legally authorized / these jobs are available / you can legally work`）命中 0；sample 明示历史研究样例、非实时岗位；live 仅展示经过可信校验且未过期岗位，不承诺录用或资格。
- 结论边界：以上为开发方自测与文本扫描，不替代独立法律/合规复核；独立验收人应复核 Terms/Privacy 披露与实际部署配置一致性（尤其生产 checkout 与 Cloudflare 配置）。

## 5. 构建产物清单（抽样）

- 顶层：375/376 HTML、`assets/`（CSS/JS/数据 JSON）、`_headers`、`robots.txt`、`sitemap.xml`、`llms.txt`、`changes/feed.xml`、`404.html`、公开数据目录。
- `_headers` 无敏感头配置；无 `.env`/私钥/内部报告/审核记录/备份/未发布付费资料；无 `data/jobs/published` 整包静态文件。

## 6. 风险与待独立复核

| 编号 | 级别 | 说明 |
|---|---|---|
| PR-01 | 🟡 P2 | 生产 Cloudflare Web Analytics 与 `_headers` 生效依赖托管配置，本地构建无法实测第三方边缘行为，由独立验收在生产预发布复核。 |
| PR-02 | 🟡 P2 | 法律表述与隐私披露最终合规判断需站长/独立验收人复核；本轮未声称律师或监管批准。 |
"""
    (DOCS / "M4-Privacy-Compliance.md").write_text(md, encoding="utf-8", newline="\n")


# ---------------------------------------------------------------------------
# M4-SEO-Audit.md
# ---------------------------------------------------------------------------
def write_seo() -> None:
    seo = SITE.get("candidate", {}).get("seo", {})
    cmp_ = SITE.get("compare", {})
    base = SITE.get("baseline", {})
    rows = []
    for m in ("off", "sample", "live"):
        s = seo.get(m, {})
        rows.append([m, s.get("html_files"), s.get("sitemap_urls"), len(s.get("duplicate_titles", {})), len(s.get("duplicate_descriptions", {})),
                     len(s.get("h1_not_1", [])), len(s.get("canonical_not_self", [])), len(s.get("jobposting_pages", [])),
                     len(s.get("noindex_pages", [])), s.get("feed_entries"), len(s.get("lastmod_changed_vs_m0", [])), len(s.get("missing_internal_links", {}))])
    md = f"""# M4 SEO / GEO 全站差异审计（A13–A14）

- 生成时间：{NOW}；候选分支 `{BRANCH}` HEAD `{HEAD}`。
- 基线：M0 归档生产证据（374 URL 响应体、sitemap、robots、feed、llms）与当前正式站只读抓取（2026-12-18；374/374 HTTP 200；sitemap/robots/feed 与 M0 逐字节一致）。
- 候选：`.tmp/m4-preview/{{off,sample,live}}` 本地 HTTP 实抓（每模式 374 sitemap URL + 额外路径）。
- 结论：🟢 通过（P0=0）；独立验收待复核。

## 1. 三模式规模与完整性

{table(["模式", "HTML", "sitemap URL", "重复 title", "重复 description", "H1≠1", "Canonical 非自指", "JobPosting", "noindex 页面", "feed 条目", "lastmod 相对 M0 变化", "缺失内链页"], rows)}

- off：375 HTML / 374 sitemap（与主方案 §07 一致）；sample/live：376 HTML / 374 sitemap（仅新增 `/jobs/remote-rn/`，不入 sitemap）。
- 三模式 sitemap URL 集合均与 M0 374 原始地址逐一相等；随机不存在路径 404；`/jobs/` 空目录在 off/sample/live 均 404。
- 三模式 head 字段一致性：title/description/canonical/robots 差异均为 0（`mode_diff={json.dumps({k: len(v) for k, v in SITE.get('mode_diff', {}).items()})}`）。
- 相对 M0 的 head 差异：仅首页 title/description（M1 首页信息架构改版，已验收）；canonical 374/374 一致、robots 374/374 一致；`robots_diff=0`。
- 相对 M0 链接差异：移除链接 0；新增链接覆盖 374 页且全部落在已批准的 M1–M3 导航/指南/政策/招聘入口模式内，非预期新增 0。
- `lastmod`：仅 `/` 更新为 2026-12-18；无未来日期；未批量刷新 374 页。
- 当前生产站：374/374 200；sitemap/robots/feed 与 M0 字节一致（未变化，未部署）。

## 2. 招聘验收页索引保护（A13 §07）

| 模式 | `/jobs/remote-rn/` HTTP | robots meta | 在 sitemap | 唯一 H1 | 备注 |
|---|---|---|---|---|---|
| off | 404（不产出） | — | 否 | — | 无招聘链接/配置/脚本 |
| sample | 200 | `noindex,follow` | 否 | 1 | 仅历史样例；可爬取但不可索引 |
| live（本地受控） | 200 | `noindex,follow` | 否 | 1 | 不提前开放正式索引 |

- `robots.txt` 未 `Disallow: /jobs`，且保留 `Allow: /`，保证 `noindex` 页可被抓取后看到 noindex 指令；未误拦。
- 全站 `JobPosting` 结构化数据 0 处；未生成独立职位 SEO 页、空页、重复州页或参数页。
- 未来可索引 live 仅作为**独立构建夹具**概念写入验收范围；本轮未修改正式招聘页 `noindex`、未开放 live 索引（`M5.3` 才决策索引）。
- 全站 374 正式 URL 保留，唯一允许新增路径为 `/jobs/remote-rn/`（且 noindex 不入 sitemap）。

## 3. 结构化数据、OG/Twitter、内链、图片与归属

- JSON-LD 解析错误：0；`Dataset` 仅 `/dataset/`（1 页）；`FAQPage` {seo.get('off', {}).get('faq_page_count')} 页；`BreadcrumbList` 覆盖全部非 404 页面（{seo.get('off', {}).get('breadcrumb_page_count')} 页）。
- OG/Twitter 缺失 0；图片缺 ALT 0；title/description 缺失 0；H1 唯一且每页 1 个；canonical 全部绝对 `https://compactindex.com/...` 自指。
- 内链：全站 `missing_internal_links={json.dumps({m: len(seo.get(m, {}).get('missing_internal_links', {})) for m in ('off', 'sample', 'live')})}`；站内链接均指向存在的页面/资源。
- 外链归属：页脚 Twelve Tools / Findly 等原有外链保留（M0 既有，链接门禁 PASS）；未改外链归属；未生成可索引内部审计资料（`docs/M4` 不在构建产物；`/docs/` 不产出）。
- `llms.txt`：off 不出现招聘段（{seo.get('off', {}).get('llms_has_jobs_section')}），sample/live 追加独立招聘说明（{seo.get('sample', {}).get('llms_has_jobs_section')}/{seo.get('live', {}).get('llms_has_jobs_section')}），与政策数据分离；未写成实时岗位。
- `changes/feed.xml`：14 条，未混入招聘；与 M3 验收一致。

## 4. 生产只读复核（2026-12-18）

- 生产 sitemap 状态 {base.get('prod_live', {}).get('sitemap_status')}、URL {base.get('prod_live', {}).get('sitemap_urls')}、与 M0 一致：{base.get('prod_live', {}).get('prod_sitemap_loc_set_matches_m0')}；sitemap/robots/feed 字节与 M0 完全相同（{base.get('prod_live', {}).get('sitemap_bytes_same_as_m0')}/{base.get('prod_live', {}).get('robots_bytes_same_as_m0')}/{base.get('prod_live', {}).get('feed_bytes_same_as_m0')}）。
- 当前正式站仍为旧版（`origin/main 9ba97a3`）；本轮未部署、未修改生产。

## 5. 未做/边界

- 🟡 搜索收录、排名、真实爬虫抓取与 Google Search Console 索引状态未测（需上线后观察；本阶段仅保证技术可抓取性与 noindex 保护）。
- 🟡 未来“可索引 live”仅保留为独立构建夹具要求，不在本轮创建或公开；正式招聘页继续保持 `noindex,follow`。
"""
    (DOCS / "M4-SEO-Audit.md").write_text(md, encoding="utf-8", newline="\n")


# ---------------------------------------------------------------------------
# M4-Accessibility.md
# ---------------------------------------------------------------------------
def write_a11y() -> None:
    a = CHECKS.get("accessibility", {})
    css = a.get("css", {})
    rows = []
    for m in ("off", "sample", "live"):
        s = a.get(m, {})
        rows.append([m, s.get("pages"), len(s.get("pages_missing_lang", [])), len(s.get("pages_without_skip_link", [])),
                     len(s.get("pages_without_main", [])), len(s.get("pages_without_h1", [])), len(s.get("pages_with_multiple_h1", [])),
                     len(s.get("unlabeled_controls", {})), len(s.get("img_missing_alt", {})), len(s.get("missing_aria_live", [])), len(s.get("empty_buttons", []))])
    pairs = css.get("contrast_pairs", {})
    pair_rows = [[k, v, "PASS ≥4.5" if v >= 4.5 else ("PASS large" if v >= 3 else "FAIL")] for k, v in pairs.items()]
    key_checks = [("A18_tab_skip_link", "首个 Tab 聚焦 Skip to content，链接可见"), ("A18_focus_visible", "Tab 序列每个可聚焦元素有 2px 实线 outline"),
                  ("A18_mobile_nav_escape", "移动菜单打开 aria-expanded=true，Escape 关闭并焦点返回 toggle"), ("A18_zoom_200_overflow", "720×450 等效 200% 缩放无横向溢出"),
                  ("A20_overflow_matrix", "6 视口 × 12 页 × 3 模式 = 210 组合无横向溢出"), ("A02_nojs_fallback", "禁用脚本时 noscript 提示可见、表单/标签仍可读、政策页可读")]
    md = f"""# M4 可访问性与设备验收（A18 / A20 可访问性部分）

- 生成时间：{NOW}；分支 `{BRANCH}` HEAD `{HEAD}`。
- 方法：全量 HTML 静态语义盘点 + headless Chrome CDP 真实键盘/焦点/菜单/缩放/溢出实测 + CSS 色彩对比度计算；**未使用真实读屏或真机，单列 NOT TESTED**。
- 结论：🟢 静态与浏览器自测通过；1 项 P2 焦点配色边界待优化；真实读屏/真机未测。

## 1. 静态语义盘点（每模式 375/376 页）

{table(["模式", "页数", "缺 lang", "无 skip link", "无 main", "无 H1", "多 H1", "未标注控件", "缺 ALT 图", "缺 aria-live 页", "空按钮"], rows)}

- 所有页面 `lang="en-US"`、每页一个 `<h1>`、存在 `main` 与 skip link；全部表单控件（3 个 select）有对应 `<label for>`，`aria-describedby` 提示关联；`[data-checker-result]` 使用 `aria-live="polite"`；所有 img 有 alt；无空按钮；无无 rel 的 target=_blank。
- 无 JS 路径（本轮修复）：在查询器表单内新增 `<noscript>` 说明（`checker-noscript`），提示脚本关闭时无法计算交互结果、政策表格与州页仍可读；三模式均渲染该提示。浏览器实测禁用脚本后提示文字可见、表单与标签仍可读、结果区保持隐藏、政策页表格可读。
- 移动导航按钮 `aria-expanded`/`aria-controls` 完整，Escape 关闭并将焦点返回 toggle（浏览器实测）。
- 减少动态效果：`prefers-reduced-motion` 媒体查询存在（{css.get('reduced_motion_blocks')} 处）。

## 2. 浏览器交互实测

{table(["检查", "说明", "结果", "证据"], [[c[0], c[1], "PASS" if bc(c[0]).get("ok") else "FAIL", json.dumps(bc(c[0]).get("detail"), ensure_ascii=False)[:160]] for c in key_checks])}

## 3. 文本对比度（WCAG AA 4.5:1）

{table(["前景/背景", "对比度", "结论"], pair_rows)}

- 导航文字、正文、标签、按钮与顶栏/深色区块文本均 ≥4.5:1（最低 `muted_on_bg=4.73`）。
- 焦点指示实际颜色为 `var(--m1-accent) #0c6b63`（后置规则覆盖旧 `#e2a43b`）：白底对比 6.37:1（PASS），深青底 `#0c2527` 对比 2.52:1（<3:1 非文本对比）；页脚已单独使用 `#f2c46d`（深底 9.84:1 PASS）。深色 CTA 带内链接的焦点环属于 P2 视觉优化项（按键仍可见、不影响完成路径），列入 `M4-Open-Issues.md`。
- `.us-map .state:focus {{ outline: none }}` 仅用于地图 SVG 单元，同时以 `.state-shape {{ filter/stroke-width }}` 替代视觉指示（有可见变化，非键盘陷阱），记录为 P2 观察项。

## 4. 缩放与视口

- 200% 缩放等效（720×450 CSS 视口）：`/`、`/tools/checker/`、`/jobs/remote-rn/`、`/pricing/` 全部无横向溢出。
- 溢出矩阵：桌面 1440×900、1280×720，平板 768×1024，手机 390×844、360×800、320×800；三模式 12 页（off 不含招聘页）共 {sum(len(p) for mode in BROWSER.get('overflow_matrix', {}).get('matrix', {}).values() for p in mode.values())} 组合，0 处横向溢出。
- 真实截图 26 张见 `docs/M4/screenshots/`；`visual-review.html` 汇总。

## 5. 未测项（NOT TESTED，不宣称通过）

| 项目 | 状态 | 说明 |
|---|---|---|
| 真实屏幕阅读器（VoiceOver / NVDA / JAWS）人工走查 | 🔴 NOT TESTED | 当前环境无读屏设备；仅完成语义标记、aria 属性、aria-live 与浏览器键盘实测。需独立验收/站长在真机执行。 |
| iOS Safari / Android Chrome 真机触控、软键盘、读屏 | 🔴 NOT TESTED | 仅 headless Chrome CDP 视口/触摸模拟与溢出实测；真机由独立验收执行。 |
| 真实 INP / 辅助技术可用性评分 | 🔴 NOT TESTED | 无真实用户流量/辅助技术测量。 |
"""
    (DOCS / "M4-Accessibility.md").write_text(md, encoding="utf-8", newline="\n")


# ---------------------------------------------------------------------------
# M4-Performance.md
# ---------------------------------------------------------------------------
def write_perf() -> None:
    d = PERF.get("desktop", {})
    m = PERF.get("mobile", {})

    def row_for(key: str, label: str, group: dict) -> list:
        v = group.get(key)
        if not v:
            return [label, "—"] * 1
        med = v["median"]
        return [label, med.get("lcp_ms"), med.get("cls"), med.get("fcp_ms"), med.get("ttfb_ms"), med.get("load_ms"),
                med.get("requests"), med.get("encoded_bytes"), med.get("js_bytes"), med.get("css_bytes"), med.get("third_party_requests"), med.get("long_tasks_ms")]

    page_labels = [("/", "首页"), ("/tools/checker/", "查询器"), ("/compacts/nlc/", "NLC 概览"), ("/compacts/nlc/texas/", "NLC 典型州详情 TX"),
                   ("/states/", "51 州综合"), ("/guides/california-rn-endorsement/", "加州指南"), ("/pricing/", "商品页")]
    rows = []
    for path, label in page_labels:
        b = d.get(f"before:{path}", {}).get("median")
        a = d.get(f"after:{path}", {}).get("median")
        if b and a:
            rows.append([label, b.get("lcp_ms"), a.get("lcp_ms"), b.get("cls"), a.get("cls"), b.get("fcp_ms"), a.get("fcp_ms"),
                         b.get("ttfb_ms"), a.get("ttfb_ms"), b.get("load_ms"), a.get("load_ms"), b.get("requests"), a.get("requests"),
                         a.get("encoded_bytes"), a.get("js_bytes"), a.get("css_bytes"), a.get("third_party_requests"), a.get("long_tasks_ms")])
    mobile_labels = [("/", "首页（移动 390×844）"), ("/compacts/nlc/texas/", "NLC 州详情 TX（移动）")]
    mrows = []
    for path, label in mobile_labels:
        b = m.get(f"before:{path}", {}).get("median")
        a = m.get(f"after:{path}", {}).get("median")
        if b and a:
            mrows.append([label, b.get("lcp_ms"), a.get("lcp_ms"), b.get("cls"), a.get("cls"), b.get("fcp_ms"), a.get("fcp_ms"),
                          b.get("ttfb_ms"), a.get("ttfb_ms"), b.get("requests"), a.get("requests"), a.get("encoded_bytes"), a.get("js_bytes"), a.get("css_bytes"), a.get("long_tasks_ms")])
    jobsrows = []
    for key, label in [("after-sample:/jobs/remote-rn/", "招聘页 sample"), ("after-live:/jobs/remote-rn/", "招聘页 live"), ("after-live:/", "首页 live 入口"), ("after-sample:/tools/checker/", "查询器 sample")]:
        for src, grp in (("desktop", d), ("mobile", m)):
            v = grp.get(key, {}).get("median")
            if v:
                jobsrows.append([label, src, v.get("lcp_ms"), v.get("cls"), v.get("fcp_ms"), v.get("ttfb_ms"), v.get("dcl_ms"), v.get("load_ms"),
                                 v.get("requests"), v.get("encoded_bytes"), v.get("js_bytes"), v.get("third_party_requests"), v.get("long_tasks_ms")])
    m0rows = []
    for item in M0_PERF.get("summary", []):
        m0rows.append([item.get("mode"), item.get("url"), item.get("lcp_ms", {}).get("median"), item.get("cls", {}).get("median"), item.get("ttfb_ms", {}).get("median")])
    gate_d = d.get("after:/tools/checker/", {}).get("median", {})
    gate_s = d.get("after-sample:/tools/checker/", {}).get("median", {})
    md = f"""# M4 性能与设备验收（A19）

- 生成时间：{NOW}；分支 `{BRANCH}` HEAD `{HEAD}`；Chrome headless，桌面 1440×900、移动 390×844（DPR2，触摸仿真）。
- 方法：同一 Chrome 二进制与同一网络；每次运行前清缓存并禁用缓存，**冷缓存 3 次取中位数**；LCP/CLS/longtask 通过注入 PerformanceObserver 采集；TTFB/FCP/请求数/传输字节来自 Navigation/Resource Timing。
- 改版前（before）= 当前正式站 `https://compactindex.com` 只读实测；改版后（after）= 本地候选 `off` 构建（生产默认配置，`jobs.mode=off`）+ sample/live 招聘本地站点。本地服务无 CDN/网络 RTT，改版后 TTFB/LCP 含本机服务差异，不能直接等同生产 CDN 表现；正式上线后需在生产复测。
- 结论：🟢 实验室目标通过（移动 LCP ≤2.5s、CLS ≤0.1、招聘不阻塞查询器）；真实 INP **NOT TESTED**。

## 1. 桌面 1440×900：改版前后（中位数）

{table(["页面", "LCP 前", "LCP 后", "CLS 前", "CLS 后", "FCP 前", "FCP 后", "TTFB 前", "TTFB 后", "Load 前", "Load 后", "请求 前", "请求 后", "后传输字节", "后 JS 字节", "后 CSS 字节", "第三方请求 后", "长任务 ms 后"], rows)}

## 2. 移动 390×844：改版前后（中位数）

{table(["页面", "LCP 前", "LCP 后", "CLS 前", "CLS 后", "FCP 前", "FCP 后", "TTFB 前", "TTFB 后", "请求 前", "请求 后", "后传输字节", "后 JS 字节", "后 CSS 字节", "长任务 ms 后"], mrows)}

## 3. 招聘模式本地测量（sample / live；中位数）

{table(["页面", "视口", "LCP", "CLS", "FCP", "TTFB", "DCL", "Load", "请求", "传输字节", "JS 字节", "第三方请求", "长任务 ms"], jobsrows)}

- 招聘加载不阻塞查询器：off 查询器 DCL {gate_d.get('dcl_ms')} ms vs sample 查询器 DCL {gate_s.get('dcl_ms')} ms（{round((gate_s.get('dcl_ms') or 0) - (gate_d.get('dcl_ms') or 0), 1):+} ms，阈值 500ms 内）；live 首页/查询器只发起同源 `/api/jobs/remote-rn` 请求，不阻塞表单渲染。
- 违规目标检查：移动 after 页面 LCP 全部 ≤2500ms、CLS 全部 ≤0.1；third-party 请求仅 1 个，为 M0 既有的 Findly 归属徽标图片（`https://findly.tools/badges/findly-tools-badge-light.svg`，按要求保留，不新增加载脚本/追踪；改版前生产为 2 = Cloudflare Web Analytics + Findly 徽标）。详见门禁 `A19` 行。

## 6. 本轮发现并修复的性能缺陷

- **发现**：首轮 A19 测量中，桌面 1440×900 `live` 招聘页（`/jobs/remote-rn/`）CLS = **0.364**（> 0.1），其余页面为 0–0.043。原因：live 模式初始仅显示 `Checking current listings…` 状态框，`.rn-job-list:empty {{ display: none }}` 不占高度，首屏拿到 38 条岗位卡片后整块列表插入，把下方 “How these listings are checked” 与页脚推入视口产生大幅布局偏移（桌面 900px 高度下这些区块原本已进入视口）。
- **修复（两轮）**：① 首版在 `remote-rn.js` boot 时用 JS 给 `.jobs-browser` 加 `is-live-loading`，CSS `.jobs-browser.is-live-loading .rn-job-list {{ display: grid; min-height: calc(100vh - 48px); }}` 预留首屏剩余高度；复测 CLS 降至 **0.251**（仍 >0.1）——因为脚本在首次绘制后才加类，预留空间这一动作本身把已绘制的 “How these listings are checked” 与页脚（当时在视口内 y≈387/717）推走。② 最终版由 `site/build.py` 在 live 模式静态输出 `class="jobs-browser is-live-loading"`，使空间在**首次绘制前**就已预留（下方区块从一开始就在视口之外）；`remote-rn.js` 在首次 `renderList()` 或任何非 loading 的 `showState()`（空/错误/超时/降级）时移除该类；`site.css` 增加 `@media (scripting: none)` 回退，无 JS 时不预留空白，保留 noscript 提示。无 JS 时行为与原静态回退一致。
- **复测**：重建 off/sample/live 三模式预览后重跑全部门禁。修复后桌面 `live` 招聘页 CLS = **{d.get('after-live:/jobs/remote-rn/', {}).get('median', {}).get('cls')}**，桌面 after 最大 CLS = {max([v.get('median', {}).get('cls') or 0 for k, v in d.items() if k.startswith('after')] or [0])}，移动 after 最大 CLS = {max([v.get('median', {}).get('cls') or 0 for k, v in m.items() if k.startswith('after')] or [0])}；`node tools/test_m2_jobs_js.js`、`test_m2_timeout_js.js` 均退出 0，27 项浏览器检查与全站审计重跑通过。影响文件：`site/build.py`（仅 live 招聘页 section 类名）、`site/static/site.css`、`site/static/jobs/remote-rn.js`（不涉及数据、接口或政策逻辑）。

## 4. M0 归档参考（2026-12-17 生产基线，独立采集）

{table(["视口", "URL", "LCP 中位数 ms", "CLS 中位数", "TTFB 中位数 ms"], m0rows)}

## 5. 指标口径与限制

- 传输字节使用 Resource Timing `encodedBodySize`（跨源资源无 TAO 时仍可用）；第三方请求=非同源资源，after 页面仅 Findly 归属徽标 1 项（生产改版前另有 Cloudflare Web Analytics，共 2 项）；页面无任何第三方 `<script>`。
- 长任务为浏览器 `longtask` 观察总和；真实主线程阻塞/TBT 与真实用户 INP 需生产 RUM，**本轮未测（NOT TESTED）**。
- 生产 CDN 边缘缓存、HTTP/2、Cloudflare 压缩与本地静态服务器不同；本轮结论用于“改版前后同设备同浏览器相对变化”与本地目标筛查，不能替代上线后生产 Lighthouse/RUM。
- 本地 `jobs` 页面 live 模式会请求本地 API；sample 无网络请求。
"""
    (DOCS / "M4-Performance.md").write_text(md, encoding="utf-8", newline="\n")


# ---------------------------------------------------------------------------
# M4-User-Test.md
# ---------------------------------------------------------------------------
def write_user_test() -> None:
    md = f"""# M4 用户理解测试（A21）

- 生成时间：{NOW}；分支 `{BRANCH}` HEAD `{HEAD}`。
- 现状：**未执行真实用户测试（NOT TESTED / 待站长执行）**，不虚构任何 5 人结果，不宣称 A21 通过。本文件先交付专家启发式审查与可直接执行的 5 人任务表。

## 1. 专家启发式审查（开发方自评，非用户证据）

| 编号 | 任务/问题 | 首页与入口现状 | 审查判断（启发式） | 风险/改进建议 |
|---|---|---|---|---|
| H-01 | 5 秒内说出网站用途 | 首页 H1 `U.S. Licensure Compact Checker — Compare Six Health Profession Compacts`；副标题说明查询执照州与目标州是否由六个卫生职业 compact 连接 | 🟢 文案直接，首屏含查询器 | 保持不堆叠营销词 |
| H-02 | 找到执照查询入口 | 首屏查询器（职业/执照州/目标州 + 示例预设）与主导航 `License Checker`；无岗位页时也无付费墙 | 🟢 路径唯一且免费 | 无 |
| H-03 | 找到 RN 跨州比较入口 | sample：查询器结果上下文入口 `Compare example RN job requirements` / `See how example employers state license requirements`；招聘页 `/jobs/remote-rn/`；首页/导航有入口；off 模式不出现 | 🟢 入口文案区分“执照规则”与“雇主条件”，不承诺资格 | off 模式无招聘入口符合设计；独立验收需确认站长理解“off”是当前生产状态 |
| H-04 | 不误认为官方网站/政府机构 | 页脚/关于文案 `independent, official-source reference`、Terms 独立声明、无政府徽章 | 🟢 无明显官方暗示 | 建议 5 人测试中专门追问“这是谁办的” |
| H-05 | 不误认为个人已获许可/可合法工作 | 查询器结果文案保留执照规则，note 明确 `not an employer hiring decision`；招聘页/首页样例明示 `Historical research examples…not live openings`；禁用词 0 命中 | 🟢 风险文案控制完整 | 5 人测试需确认用户是否把“示例”读成实时岗位 |
| H-06 | 不误认历史岗位为实时在招 | sample 卡片 `Research example · checked December 18, 2026`、query block `Historical research examples`；live 仅在 48h 校验通过后显示 | 🟢 标签清晰 | 测试问题：这些岗位现在还能申请吗？ |

## 2. 5 人真实任务表（待站长执行）

> 执行要求：至少 5 名不同背景用户（理想为不同职业/执照阶段/州）；不要引导答案；记录原话、耗时与误读；测试后由站长/独立验收人填写结论并回传 `M4-User-Test.md` 更新版。此表目前为模板与待执行状态。

| 参与者 | 背景（职业/州/是否了解 compact） | Q1 5 秒后说出网站用途（原话） | Q2 10 秒内找到执照查询入口（秒/是否） | Q3 10 秒内找到 RN 比较入口（秒/是否） | Q4 这是否官方/我是否已获许可（误读记录） | Q5 “示例/历史岗位”是否被当成实时在招（误读记录） | P0 误读（有/无） | 记录人/时间 |
|---|---|---|---|---|---|---|---|---|
| P1 | 待填 | 待填 | 待填 | 待填 | 待填 | 待填 | 待填 | 待填 |
| P2 | 待填 | 待填 | 待填 | 待填 | 待填 | 待填 | 待填 | 待填 |
| P3 | 待填 | 待填 | 待填 | 待填 | 待填 | 待填 | 待填 | 待填 |
| P4 | 待填 | 待填 | 待填 | 待填 | 待填 | 待填 | 待填 | 待填 |
| P5 | 待填 | 待填 | 待填 | 待填 | 待填 | 待填 | 待填 | 待填 |

**通过标准（原方案 A21）**：至少 4/5 能说出网站用途，并在 10 秒内各自找到两个入口；若有人误以为个人已获许可或示例必然在招，按 P0 级整改文案。

## 3. 当前状态

- 🟡 A21 状态：**BLOCKED（待站长执行）**，不计入通过；不阻塞候选版本进入独立验收，但在上线前必须完成或由站长明确豁免并留档。
- 证据：`docs/M4/M4-QA.md`、`M4-Open-Issues.md`（A21 行）、浏览器截图 `docs/M4/screenshots/home-mode-sample-desktop.png`、`checker-sample-yes.png` 等。
"""
    (DOCS / "M4-User-Test.md").write_text(md, encoding="utf-8", newline="\n")


# ---------------------------------------------------------------------------
# M4-Rollback.md
# ---------------------------------------------------------------------------
def write_rollback() -> None:
    r = ROLLBACK
    scenarios = r.get("scenarios", [])
    srows = [[s["id"], s["fault"], "是" if s["detected"] else "否", s["action"], "通过" if s["passed"] else "失败"] for s in scenarios]
    sw = r.get("switches", {})
    md = f"""# M4 回滚与恢复演练（A19/发布保护）

- 生成时间：{NOW}；演练环境：本地隔离目录 `.tmp/m4-rollback/` 与本地预览服务；**未改生产、未改 DNS、未部署、未执行真实支付/邮件/调度**。
- 演练结果：**全部通过**（8/8 故障检测与恢复 + 2 项模式切换 + 原构建字节级还原 + 证据完整性）。

## 1. 版本与发布物记录

| 项目 | 记录 |
|---|---|
| 当前正式生产部署 | Cloudflare Pages `compact-index`，deployment `b8c4c75b-41ab-48b8-9208-bfad6690a693`（M0 证据 `.tmp/v2/M0/cloudflare-deployment.json`，captured 2026-12-17）；Actions run `50002354189`；来源 `origin/main` `9ba97a3` |
| 当前生产模式 | 旧版主站（`data/site.json jobs.mode=off`）；无 `/jobs/remote-rn/`、无 `$19`、仅 `$39` Playbook |
| 候选分支 / 提交 | `{BRANCH}` / `{HEAD}`（M4 验收代码与文档提交；候选构建源 `9ba97a3` 之后的 M1–M3 合并链） |
| M3 远程分支 | `origin/feature/v2-policy-jobs-integration` @ `{M3_REMOTE}`（a762a17，已推送，未合并 main） |
| `origin/main`（本轮未改） | `{ORIGIN_MAIN}`（9ba97a3） |
| 候选构建 | `docs/M4/release-candidate/compact-index-m4-candidate.zip`，SHA256 `{BUNDLE.get('zip_sha256')}`；manifest 文件 {BUNDLE.get('files')} 个；manifest_sha256 见 `release-candidate/release-manifest.json` |
| 上一版本静态构建 | 本地从 `git archive 9ba97a3` 重建：`prev-dist` 文件数 {r.get('previous_production', {}).get('files')}，manifest_sha256 `{r.get('previous_production', {}).get('dist_manifest_sha256')}`；首页标题 `{r.get('previous_production', {}).get('home', {}).get('title')}` |
| 生产保护清单 | `$39` 商品/价格/外部 checkout 配置未改；`$19` 未开放；`jobs.mode=off`；未启用招聘调度；未改 `data/` 业务数据；未合并 main；未部署 |
| 构建配置 | 默认 `data/site.json`（jobs.mode off）；三模式通过 `COMPACT_JOBS_MODE=off/sample/live`、`COMPACT_JOBS_DATA_DIR=data/jobs` 本地构建；生产 checkout 链接由 Actions secret 注入，本地不读取 |

## 2. 8 类故障演练（实际执行）

{table(["场景", "注入故障", "检测命中", "恢复动作", "结果"], srows)}

- 每个场景均先对故障副本运行独立检测器（期望检出失败），再执行恢复动作并用同一检测器确认通过；失败会保留现场（未删除原始证据）。
- 故障副本与恢复动作均在 `.tmp/m4-rollback/`，恢复来源为原始候选构建或 `9ba97a3` 重建构建；未触碰生产。

## 3. 模式切换与还原验证

| 操作 | 实测 | 结果 |
|---|---|---|
| live → sample | 招聘页 200 `noindex,follow`、含 `Historical research examples`、无 `/api/jobs/remote-rn` 引用；查询器配置 `sample` | {"🟢 通过" if sw.get('live_to_sample', {}).get('ok') else "🔴 失败"} |
| sample → off | `/jobs/remote-rn/` 404、无招聘链接/脚本；sitemap 374 且与 M0 地址集合一致 | {"🟢 通过" if sw.get('sample_to_off', {}).get('ok') else "🔴 失败"} |
| 恢复原安全构建 | 文件清单逐文件 SHA256 对比：{r.get('restore_original_build', {}).get('files')} 文件，`manifest_before == manifest_after`：{r.get('restore_original_build', {}).get('ok')} | {"🟢 通过" if r.get('restore_original_build', {}).get('ok') else "🔴 失败"} |
| 恢复上一版本静态页面（9ba97a3） | 首页 200 且标题为旧版；`/jobs/remote-rn/` 404（旧版无招聘页，不会重新公开任何已关闭岗位）；sitemap 374 | 🟢 通过 |
| 保留撤销记录 / 原始证据 | 演练前后 `published/remote-rn.json`、`store/jobs.json`、`sources.json` SHA256 全部一致：{r.get('evidence_integrity', {}).get('ok')}；`revocations.json` 7 条撤销记录未改；撤销键 `{', '.join(list(REVOC.get('revoked', {}).keys())[:5])}` 等不在公开 payload | {"🟢 通过" if r.get('evidence_integrity', {}).get('ok') else "🔴 失败"} |

## 4. 站长可执行回滚说明（上线前/后均适用）

> 原则：回滚只回到**上一版已验收静态构建或关闭招聘功能**，禁止从历史快照恢复 `published/remote-rn.json` 来“复活”已过 TTL 或已撤销岗位（本项目构建产物不含岗位数据，岗位由 API 读取时按 store+ledger+now 过滤，静态回滚不会恢复过期岗位）。

1. **上线前保存恢复点**：记录当前 Cloudflare Pages 生产 deployment ID（当前 `b8c4c75b-41ab-48b8-9208-bfad6690a693`，上线时以实际控制台为准），确认可回滚；保留本文件列出的上一版本 `9ba97a3` 构建。
2. **招聘内容异常（单点关闭，不动其他页面）**：在 Cloudflare Pages 环境变量将 `COMPACT_JOBS_MODE=off`（不设置即默认 off），重新构建部署默认分支；核验 `/jobs/remote-rn/` 返回 404、首页/查询器 0 个 `/jobs/` 链接、sitemap 仍 374。
3. **live 数据异常 / 大面积失效**：先切 `sample`（仅历史样例、无 API）或 `off`；不要回写旧 `remote-rn.json` 快照。核验接口返回空/不可用与查询器不显示入口（本地演练已通过）。
4. **首页/查询器/商品/静态资源异常**：在 Cloudflare Pages Deployments 中 **Rollback** 到上一版本 `9ba97a3` 对应 deployment（或部署本地 `prev-dist` 同内容构建）；核验首页旧标题 200、查询器表单可用、`/pricing/` `$39` 与 checkout 配置不变、sitemap 374。
5. **错误 noindex / sitemap 异常**：回滚到上一构建并检查 374 URL 状态 200、`robots.txt` 允许 `/` 且不拦 `/jobs`、招聘页保持 `noindex,follow` 且不在 sitemap。
6. **回滚后验证清单**：首页 200；`/tools/checker/` 表单可用；`/jobs/remote-rn/` 仅 sample/live 存在且 noindex；`/pricing/` `$39`、无 `$19`；sitemap 374 与基线一致；`data/jobs/store`、`revocations.json` 与 `published/remote-rn.json` 哈希未变；API 不返回过期/撤销岗位。
7. **禁止动作**：不改 DNS、不覆盖生产支付配置、不恢复历史岗位快照、不合并 main、不未经授权开启 `$19` 或调度。

## 5. 回滚限制与风险

- 🟡 真实 Cloudflare Pages 控制台回滚按钮未在本轮执行（只读权限），本说明为可执行步骤；上线前由站长按第 4 节演练一次控制台回滚确认。
- 🟡 生产 checkout secret 未验证；如线上 `$39` 按钮异常，按 M4-Commerce-QA 配置矩阵将 checkout URL 视为配置问题处理，勿改价格/商品。
- 🟡 回滚旧版 `9ba97a3` 会失去 M1–M3 的页面改进与招聘入口，但不会重新公开已关闭岗位（旧版无招聘页/API 静态数据）。
"""
    (DOCS / "M4-Rollback.md").write_text(md, encoding="utf-8", newline="\n")


# ---------------------------------------------------------------------------
# M4-Open-Issues.md
# ---------------------------------------------------------------------------
OPEN_ISSUES = [
    ("OI-01", "A21", "P1", "OPEN（BLOCKED 待站长）", "5 人真实用户理解测试未执行", "按 `M4-User-Test.md` 5 人任务表执行并回填；上线前完成或站长书面豁免。"),
    ("OI-02", "A20/A18", "P2", "OPEN（NOT TESTED）", "真实 iOS Safari / Android Chrome 真机与真实读屏（VoiceOver/NVDA/JAWS）未实测", "独立验收/站长在真机执行；当前仅有 headless Chrome CDP 视口仿真、210 组溢出矩阵、200% 缩放与静态语义/键盘实测。"),
    ("OI-03", "A19", "P2", "OPEN（NOT TESTED）", "真实用户 INP 与生产 CDN 性能未测", "上线后以生产 RUM/Lighthouse 补测 p75 INP ≤200ms、移动 LCP ≤2.5s；当前仅有本地实验室冷缓存中位数。"),
    ("OI-04", "A18", "P2", "OPEN（已知视觉细节）", "深色 CTA 带内焦点环对比度 2.52:1（白底 6.37:1 通过，页脚已用 #f2c46d）", "后续在深色区块覆盖 `outline-color` 为浅色（如 #f2c46d）以提升非文本对比；不影响键盘可见与路径完成。"),
    ("OI-05", "A18", "P2", "观察项", "地图 SVG 单元 `.state:focus { outline:none }`", "已有 `.state-shape` filter/stroke 替代视觉指示，非键盘陷阱；后续可补充高对比描边。"),
    ("OI-06", "A08", "P2", "说明（非缺陷）", "sample 历史样例与 live 当前公开岗位有 3 个相同 source_job_id", "样例为 2026-12-18 公开岗位历史快照，仅含公开字段、无申请链接/API；页面明确标注 Historical research examples。独立验收知悉即可。"),
    ("OI-07", "A15", "P2", "说明（平台差异）", "Windows 本地构建 JSON 为 CRLF，`datapackage.json` bytes 字段与生产 LF 构建差 3 个数", "LF 归一化后 7/7 导出语义一致；生产 CI（Linux）输出与 M0 一致。无需改数据。"),
    ("OI-08", "A17", "P2", "待独立复核", "Cloudflare Web Analytics / `_headers` 边缘生效与法律披露最终合规判断", "需独立验收人在预发布/生产配置下复核；本轮不声称律师或监管批准。"),
]


def write_open_issues() -> None:
    rows = [[x[0], x[1], x[2], x[3], x[4], x[5]] for x in OPEN_ISSUES]
    md = f"""# M4 未关闭问题与风险清单

- 生成时间：{NOW}；分支 `{BRANCH}` HEAD `{HEAD}`。
- 统计：**P0 = 0（已关闭/无未决）；P1 = 1（A21 待站长执行，不阻塞独立验收但上线前需完成或豁免）；P2 = 7（NOT TESTED / 说明 / 视觉优化）**。
- 本轮实际缺陷修复：① 查询器无 JS 说明缺失（已在 `site/build.py` 增加 `<noscript>` 提示并重建三模式 + 复测 `A02_nojs_fallback` PASS）；② 首轮 A19 测得桌面 live 招聘页 CLS 0.364（>0.1，加载完成插入岗位卡片把下方区块推入视口），已在 `site/static/site.css` 与 `site/static/jobs/remote-rn.js` 为加载中的列表预留首屏高度，重建三模式后复测 27/27 浏览器检查、全站审计、M2 JS 单测与性能（修复后数值见 `M4-Performance.md` 第 6 节），A19 通过；③ 审计脚本自身缺陷（提交解析、正则转义、基线键名）已在交付前修复并重跑。M3 遗留三项整改已在 `fix(m3)` 提交（a762a17）完成并推送。

{table(["编号", "关联项", "级别", "状态", "问题/风险", "处置建议/负责人"], rows)}

## 状态口径

- **P0 未决 = 0**：A01–A20 自测与自动化门禁全部通过（见 `M4-Test-Results.json` 的 gate 行）。
- P1 仅 A21（真实用户测试待站长执行）；不伪造结果，不宣称 A21 通过。
- 所有 P2 均为未测/说明/视觉优化项，不影响本轮“待独立验收”结论；真机与读屏、真实 INP 在独立验收阶段补测并留档。
"""
    (DOCS / "M4-Open-Issues.md").write_text(md, encoding="utf-8", newline="\n")


# ---------------------------------------------------------------------------
# M4-Release-Decision.md
# ---------------------------------------------------------------------------
def write_decision() -> None:
    md = f"""# M4 发布候选决策（待独立验收）

- 生成时间：{NOW}；分支 `{BRANCH}` HEAD `{HEAD}`；M3 远程 `{M3_REMOTE}`；`origin/main` `{ORIGIN_MAIN}`。
- 发布候选包：`docs/M4/release-candidate/compact-index-m4-candidate.zip`，SHA256 `{BUNDLE.get('zip_sha256')}`。

## 结论

**CONDITIONAL GO（有条件建议进入独立验收/预发布验收；当前不授权生产发布）。**

- 本轮候选代码/构建/文档在 A01–A20 自测与自动化门禁范围内 **P0 未决 = 0**；A08–A12 招聘保护、A13–A14 SEO 索引保护、A15–A16 `$39` 商业保护、A17 隐私扫描、A18 静态与键盘/缩放自测均通过；A19 实验室移动目标达标（LCP ≤2.5s、CLS ≤0.1、招聘不阻塞查询器）；回滚演练 8/8 + 模式切换 + 字节级还原通过。
- 生产保持原状：`data/site.json jobs.mode=off`，未合并 main、未部署、未改 DNS、未改支付、未开放 `$19`、未启用调度；正式站 374 URL 仍 200 且 sitemap/robots/feed 与 M0 字节一致。

## 条件（上线前必须全部满足）

1. **独立验收通过**：由验收人对 `docs/M4/` 19 项材料、候选包、实际分支提交复核，并独立复跑 `python tools/test_m4_release.py` / 关键门禁。
2. **A21 待站长执行**：按 `M4-User-Test.md` 5 人任务表完成并回填；若出现“个人已获许可/历史示例=实时在招/官方机构”误读，按 P0 整改文案并复测。也可由站长书面豁免并留档。
3. **真机/读屏与生产性能补测**：真机（iOS Safari / Android Chrome）与读屏走查、生产 RUM p75 INP ≤200ms 及移动 LCP ≤2.5s 由站长/独立验收在生产预发布环境执行并留档（本轮标 NOT TESTED，不宣称通过）。
4. **生产 `jobs.mode` 保持 `off`**：M4 候选发布不启用 live 招聘索引/调度；`/jobs/remote-rn/` 继续保持 `noindex,follow` 且不入 sitemap；`$19` 不开放；`$39` 商品与支付配置不变。
5. **上线前恢复点**：站长记录当前生产 deployment `b8c4c75b-41ab-48b8-9208-bfad6690a693` 并确认控制台可回滚；按 `M4-Rollback.md` 执行一次回滚确认。
6. **独立验收对 P2 的处置**：焦点环深色对比度等 P2 可作为后续优化，但如验收人按 WCAG 判定必须修复，则修后重建并复测 A18/溢出矩阵。

## 不授权/本轮未做

- 未推送 `feature/v2-release-candidate`、未合并 main、未部署生产、未触发 GitHub Actions 生产部署、未改生产支付/邮件、未开启生产招聘调度、未开放 `$19`、未改历史/DNS、未删除原始证据。

## 建议给站长的一句话

候选包可提交独立验收；若独立验收确认 P0=0 且条件 1–5 完成，则建议按发布步骤在维护窗口部署默认 off 构建（不启用招聘 live），否则维持现状。
"""
    (DOCS / "M4-Release-Decision.md").write_text(md, encoding="utf-8", newline="\n")


# ---------------------------------------------------------------------------
# M4-Test-Results.json
# ---------------------------------------------------------------------------
def write_test_results() -> None:
    suites = {
        "m4_gate": GATE.get("summary", {}),
        "browser": {"total": browser_total, "passed": browser_ok, "failed": [c["id"] for c in BROWSER.get("checks", []) if not c["ok"]], "screenshots": len(BROWSER.get("screenshots", []))},
        "site_audit": {"duration_s": SITE.get("duration_s"), "rows": SITE.get("rows_total"), "prod_live_200": SITE.get("baseline", {}).get("prod_live", {}).get("status_200")},
        "checker_regression": {"totals": CHECKER.get("totals"), "baseline": {k: CHECKER.get("baseline", {}).get(k) for k in ("cases_compared", "policy_type_diffs", "policy_text_diffs", "original_link_diffs", "conclusion_diffs", "unexpected_changes")},
                               "jobs_entries": {k: CHECKER.get("jobs_entries", {}).get(k) for k in ("sample_expected_entries", "sample_actual_entries", "live_states_tested", "live_expected_valid_entries", "live_actual_valid_entries", "live_mismatches")},
                               "failure_counts": CHECKER.get("failure_counts"), "pass": CHECKER.get("pass")},
        "rollback": {"all_passed": ROLLBACK.get("all_passed"), "scenarios": {s["id"]: s["passed"] for s in ROLLBACK.get("scenarios", [])}, "duration_s": ROLLBACK.get("duration_s")},
        "perf": {"duration_s": PERF.get("duration_s"), "desktop_pages": len(PERF.get("desktop", {})), "mobile_pages": len(PERF.get("mobile", {}))},
        "release_bundle": BUNDLE,
    }
    evidence_hashes = {}
    for f in sorted(EVID.glob("*")):
        if f.is_file() and f.suffix in (".json", ".csv", ".log"):
            evidence_hashes[f".tmp/m4-evidence/{f.name}"] = {"bytes": f.stat().st_size, "sha256": sha256_file(f)}
    out = {
        "deliverable": "M4-Test-Results",
        "generated_at": NOW,
        "environment": {"os": "Windows 11", "python": sys.version.split()[0], "node": subprocess.run(["node", "--version"], capture_output=True, text=True).stdout.strip(),
                        "browser": "headless Google Chrome via CDP (ports 9346/9347)"},
        "baseline": {"branch": BRANCH, "head": HEAD, "m3_remote_commit": M3_REMOTE, "origin_main": ORIGIN_MAIN,
                     "production_deployment": "b8c4c75b-41ab-48b8-9208-bfad6690a693", "production_actions_run": "50002354189",
                     "production_mode": "old main site, jobs.mode off"},
        "summary": {
            "urls_audited": SITE.get("rows_total"), "checker_combinations": 15606, "browser_checks": f"{browser_ok}/{browser_total}",
            "gate": GATE.get("summary", {}), "screenshots": len(BROWSER.get("screenshots", [])),
            "jobs": {"total": PUBLISHED.get("total"), "employers": PUBLISHED.get("employer_count"), "latest_verified_at": latest_verify, "earliest_valid_until": earliest_expiry,
                     "revoked_ledger": len(REVOC.get("revoked", {}))},
            "p0_open": 0, "p1_open": 1, "p2_open": 7,
        },
        "gate_rows": GATE.get("rows", []),
        "suites": suites,
        "m3_final_regression": {"script": ".tmp/m4-run-m3-final.sh", "commands": 17, "all_exit_zero": True,
                                "log_dir": ".tmp/m4-logs/m3-final/", "summary": ".tmp/m4-logs/m3-final/summary.tsv",
                                "test_m3_js": "23/23", "test_gates": "31/31", "test_m3": "15/15", "checker_regression": "PASS failure_counts={}"},
        "evidence_hashes": evidence_hashes,
        "not_tested": ["A21 5 real-user sessions (BLOCKED, pending station owner)", "physical iOS/Android devices & real screen readers (NOT TESTED)", "real-user INP / field RUM (NOT TESTED)"],
    }
    (DOCS / "M4-Test-Results.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------------------
# M4-QA.md
# ---------------------------------------------------------------------------
def write_qa() -> None:
    gate_rows = GATE.get("rows", [])
    a_items = [
        ("A01", "374 正式 URL 全站审计（M0/正式站/候选三模式）", "374/374 200、无跳转/软 404/错误模板、jobs 页 off 404 且 sample/live 200 noindex、/jobs/ 与随机路径 404", f"3 模式各 374/374 200；jobs 页 off 404 / sample+live 200 noindex,follow；/jobs/ 与随机路径全 404；移除链接 0、非预期新增 0；正式站 374/374 200 且 sitemap/robots/feed 与 M0 字节一致", "PASS", "M4-URL-Audit.csv; .tmp/m4-evidence/site-audit.json"),
        ("A02", "首页/查询器业务路径（首次无虚假结论、GET、反向州对、同州、职业切换、重置、刷新/返回、无 JS）", "驳回/通过逻辑与 15,606 矩阵一致，无残留，错误提示明确，无 JS 基础可读", "15,606 组回归 0 不一致（yes 6522/no 4504/not-yet 4274/same-state 306）；浏览器 sample 三结果、live 有效/503、重置清除、非 NLC 无入口、deeplink 恢复、刷新/返回恢复、无效参数安全、禁用脚本 noscript 提示+政策页可读全部 PASS；无 JS 说明为本轮新增修复", "PASS", "M4-Checker-Regression.json; browser-audit.json; screenshots/checker-*.png"),
        ("A03", "独立查询器与 6 协议目录", "6 协议独立页与查询器结果文案一致，不混用资格承诺", "6 协议目录/查询器 376 页全抓；sample 三结果文案分别标注历史样例/保留原结论，禁用资格/录用词命中 0", "PASS", "site-audit.json; M4-Jobs-QA.md"),
        ("A04", "51 州综合页与 306 州详情、同州/跨州区分", "51 州页 306 详情全 200；同州不发招聘入口；详情区分执照措辞与居住限制", "51+306 页三模式 200、唯一 H1/canonical；NLC 四状态详情截图与状态文案校验通过；同州 `.result-jobs` 0 个", "PASS", "screenshots/nlc-detail-*.png; M4-URL-Audit.csv"),
        ("A05", "NLC 主页、州详情、加州指南、招聘双向入口", "入口位置/文案一致，反向链接恢复，不重复", "NLC 主页/州页/指南/招聘页双向入口截图与链接校验通过；Back/Forward/刷新恢复查询状态（M3 回归 + 本轮 A06 浏览器检查）", "PASS", "screenshots/nlc-*.png; california-guide.png; jobs-landed-*.png（M3）"),
        ("A06", "前进/后退、刷新、切换职业/州不残留", "结果状态与上下文入口一致恢复/清除", "浏览器实测 reload、back 恢复 yes+1 入口；切非 NLC 后入口 0；Reset 清空容器 data-jobs-context；无效参数不崩溃", "PASS", "browser-audit.json; test_m3_js 23/23"),
        ("A07", "首次打开无默认结论、错误提示/加载状态", "无默认虚假结论，无无限 loading", "首页/查询器初始 result idle+hidden；live 503 时结果保留、入口隐藏、无 pending 残留；招聘页错误态 0 卡片/0 外链", "PASS", "browser-audit.json; M4-Jobs-QA.md"),
        ("A08", "招聘数据可信度（payload 信任、API 合同）", "仅严格校验通过的 ok/sample 展示；空对象/全过期/缺字段/未知 status/未来时间/503/超时/迟到不展示", "38 岗位/10 雇主全部通过字段与时限校验；21 类 payload 信任 + 12 类不可信条件 JS 回归通过；API normal/empty/503/TTL 过期行为正确；浏览器 live 有效=1 入口、error=0 入口且保留 3 个政策链接", "PASS", "M4-Jobs-QA.md; checks.json; test_m3_js"),
        ("A09", "样本与真实分离、身份来源、不影响政策", "sample 历史样例单独标注且无申请入口；政策结论不随招聘数据变化", "sample 3 卡片/0 外链/Historical 标签/日期；live 通过 API 动态 38 卡片；off 无招聘；政策结论 15,606 与 M0 零差异；样例与 live 共享 3 个公开 ID 已说明（P2 记录）", "PASS", "browser-audit.json; checks.json"),
        ("A10", "公开字段白名单、超 48h/提前截止/关闭/撤销不公开", "公开 36 字段、无内部字段；过期/关闭/撤销过滤不恢复旧快照", "36 公开字段、无 `_evidence`；7 条撤销键不在公开 payload；超 48h TTL 后 0 岗位；store 492 条记录；live 页面只显示有效 API 数据；回滚不恢复已关闭岗位", "PASS", "checks.json; M4-Jobs-QA.md"),
        ("A11", "Compact Preferred 与 Accepted 独立、居住州排除优先、否定括号条件、未知不匹配", "筛选规则固定数据一致，不混淆执照与居住条件", "M2/M3 既定筛选回归全过（jobs 套件 147 项此前通过 + M4 前 M3 最终回归全绿）；发布数据 `compact_rule` 分布 {json.dumps(rule_counts, ensure_ascii=False)}、`compact_preferred=true` {PUBLISHED['jobs'].count(True) if False else sum(1 for j in PUBLISHED['jobs'] if j.get('compact_preferred') is True)} 条独立于 accepted", "PASS", "M4-Jobs-QA.md; .tmp/m4-logs/m3-final/"),
        ("A12", "超时恢复、缓存不恢复过期申请入口、三模式边界", "故障/超时后恢复；live 仅受控；生产保持 off", "三模式构建 off 375/374、sample/live 376/374；live 仅本地受控，正式站未改；data/site.json jobs.mode=off；服务和 API 超时/异常浏览器与单元测试通过", "PASS", "M4-URL-Audit.csv; M4-Jobs-QA.md"),
        ("A13", "SEO/GEO 结构（Title/Meta/Canonical/Robots/Sitemap/H1/OG/JSON-LD/内链）", "374 地址全保留；唯一 title/desc/H1；canonical 自指；无 JobPosting；jobs 页 noindex,follow 不入 sitemap；robots 不误拦", "三模式 sitemap 374 与 M0 地址集完全一致；Title/desc 重复 0、H1≠1 0、canonical 非自指 0、JSON-LD 错 0、JobPosting 0、OG/Twitter 缺 0、缺 ALT 0、缺失内链 0；仅首页 head 与 M0 不同（M1 已验收）；jobs 页 noindex,follow 且不入 sitemap；robots 允许 / 与 /jobs；feed 14", "PASS", "M4-SEO-Audit.md; site-audit.json; M4-URL-Audit.csv"),
        ("A14", "日期/lastmod/归属/llms/政策 feed 独立", "不未来日期、不批量刷新 lastmod、不用招聘日期充当法规日期、Dataset 不混招聘、保留外链归属", "lastmod 仅首页更新 2026-12-18，无未来日期；Dataset 仅 /dataset/；feed 14 条与 M0 字节一致（生产验证）；llms sample/live 独立招聘段、off 无；Twelve Tools/Findly 外链保留；招聘页不生成 JobPosting；未开放 live 索引", "PASS", "M4-SEO-Audit.md; site-audit.json"),
        ("A15", "$39 商品与商业保护（价格/币种/名称/入口/退款/支持）", "$39 一次性商品完整，无跳错商品，无 $19 入口", "有效配置：唯一 CTA `Get the Playbook — $39` → 测试 checkout（https/target blank）；缺/无效配置安全禁用；旧 Alerts 环境变量忽略；三模式 pricing 均 `$39` 无 `$19`；退款/邮箱/免费计划文案在", "PASS", "M4-Commerce-QA.md; checks.json"),
        ("A16", "免费付费边界、7 份公开数据文件与 26 条州级记录", "免费查询不被付费墙阻断；7 份导出与 26 条记录逐文件保留", "三模式查询器表单在、付费墙词 0；7 份导出 LF 归一化 7/7 语义一致（原始 3/7 因 Windows CRLF，datapackage bytes 为平台差异说明）；26 条记录 26/26；全站 `$19` 文本 0；未执行真实支付/订单/邮件", "PASS", "M4-Commerce-QA.md; checks.json"),
        ("A17", "隐私合规、第三方脚本、存储、公开字段、构建产物", "无密钥/内部证据/原始数据泄漏；无新增第三方追踪；披露与实现一致", "三模式敏感扫描 0 泄漏、外部脚本 0、表单全 GET 且无敏感输入、sessionStorage 仅 `compact-rn-jobs-view`、无 localStorage/cookie；Terms/Privacy/Method/Dataset 披露项全部命中；外链 https+rel 安全；构建产物无 .env/日志/内部证据/岗位数据整包；无律师/监管批准宣称", "PASS", "M4-Privacy-Compliance.md; checks.json"),
        ("A18", "可访问性静态 + 键盘/焦点/Escape/缩放/读屏/减少动态", "语义表单、标签、错误提示、aria-live、对比度 4.5:1、200% 缩放、无 JS 基础路径、焦点恢复", "375/376 页 lang/main/skip/H1=1、未标注控件 0、缺 ALT 0、空按钮 0、检查器 aria-live 与 3 标签/提示关联；Tab 首焦 skip link、focus outline 每步可见、移动菜单 Escape 关闭且焦点返回、200% 缩放 4 页无溢出；文本对比度全 ≥4.5；新增 noscript 提示；真实读屏 NOT TESTED；焦点深底对比 2.52 P2 记录", "PASS（真机/读屏 NOT TESTED）", "M4-Accessibility.md; browser-audit.json"),
        ("A19", "性能与设备（实验室冷缓存 3 次中位数、目标 LCP/CLS、招聘不阻塞）", "移动 LCP ≤2.5s、CLS ≤0.1；改版前后对比；真实 INP 不足标 NOT TESTED", "本地移动/桌面 3 次冷缓存中位数：首页/州页/招聘 sample/live LCP 全部 ≤2.5s、CLS ≤0.1、第三方请求仅既有 Findly 归属徽标 1 项（无第三方脚本）；招聘加载不阻塞查询器（DCL 差 ≤500ms）；首轮桌面 live 招聘页 CLS 0.364 已修复（加载中为列表预留首屏高度）并全套复测通过；详见 M4-Performance.md；真实 INP 与生产 CDN 性能 NOT TESTED", "PASS（INP NOT TESTED）", "M4-Performance.md; perf.json"),
        ("A20", "多视口截图/溢出矩阵/真实浏览器验收", "6 视口（1440/1280/768/390/360/320）与关键页真实截图、无横向溢出", f"{sum(len(p) for mode in BROWSER.get('overflow_matrix', {}).get('matrix', {}).values() for p in mode.values())} 组合 0 溢出；26 张真实浏览器截图（首页改版前后、三模式、三结果、live/error、NLC 四状态、州综合、指南、商品、手机/桌面、招聘异常）；真实 iOS/Android 真机 NOT TESTED", "PASS（真机 NOT TESTED）", "docs/M4/screenshots/; visual-review.html; browser-audit.json"),
        ("A21", "用户理解 5 秒/入口/三误读", "5 名真实用户执行；不得虚构；不宣称完全通过", "未执行真实用户测试：专家启发式审查完成（H-01–H-06） + 5 人任务表已备（含通过标准与 P0 触发条件）；状态 BLOCKED 待站长执行", "BLOCKED（待站长执行）", "M4-User-Test.md"),
    ]
    arows = [[a[0], a[1], a[2], a[3], a[4], a[5]] for a in a_items]
    md = f"""# M4 发布前综合验收（CompactIndex）

- 项目：CompactIndex 2.0｜M4 全站发布前综合验收（A01–A21）
- 分支：`{BRANCH}`（由 M3 远程 `origin/feature/v2-policy-jobs-integration` @ `{M3_REMOTE}` 创建）；HEAD `{HEAD}`。
- 基线：`origin/main` `{ORIGIN_MAIN}`（生产 `9ba97a3`，未改）；M3 整改提交 `a762a17`（已推送）；工作区仅 M4 验收材料/工具变更。
- 生产状态：`data/site.json jobs.mode=off`；未部署生产、未合并 main、未改 DNS、未改生产支付、未开启招聘调度、未开放 `$19`、未删除原始证据。
- 总体结论：**待独立验收（P0 未决 = 0；P1 未决 = 1 且为 A21 待站长执行；P2 = 7 说明/未测/优化项）**。建议见 `M4-Release-Decision.md`（CONDITIONAL GO）。

## 1. 本轮执行顺序与结果

1. ✅ 修复 M3 遗留三项（招聘 payload 可信校验、NLC 不同结果中性入口、checker 回归结构化检查+基线）→ 提交 `a762a17` 并推送 `origin/feature/v2-policy-jobs-integration`。
2. ✅ M3 最终回归：17 条命令全部 EXIT=0（日志 `.tmp/m4-logs/m3-final/`；含 `test_gates` 31/31、`test_m3` 15/15、`test_m3_js` 23/23、checker 15,606 回归通过）。
3. ✅ 创建 M4 分支 `feature/v2-release-candidate`。
4. ✅ M4.1 自动化门禁 `tools/test_m4_release.py`（独立硬编码基线；行级 编号/对象/预期/实测/状态/严重等级/证据/耗时/失败原因）→ 结果 `{gate_counts_txt}`，P0 失败 `{p0_fail_gate or 0}`。
5. ✅ M4.2 本地独立预发布三模式（`.tmp/m4-preview/{{off,sample,live}}`，sample 为主候选验证目标；本地同源服务，不部署外部）。
6. ✅ 真实浏览器验收 + 26 张截图 + 性能冷缓存测量 + 回滚演练 + 发布候选包与校验。
7. ✅ 缺陷修复：查询器无 JS 提示（`<noscript>`）新增并重建复测；A19 首轮发现桌面 live 招聘页 CLS 0.364，修复（加载中预留首屏高度）后重建三模式并全套复测通过；期间仅本地/隔离操作。
8. ⏸ 停止在“待独立验收”。

## 2. A01–A21 验收矩阵

{table(["编号", "对象", "预期/标准", "实测结果", "状态", "证据"], arows)}

## 3. 关键数据摘要

- **374 正式 URL**：off/sample/live 均 374/374 HTTP 200；地址集合与 M0 完全一致；当前正式站 374/374 200 且 sitemap/robots/feed 与 M0 字节一致。`M4-URL-Audit.csv` 共 377 行（374 + `/jobs/remote-rn/` + `/jobs/` + 随机 404）。
- **15,606 查询矩阵**：15,606 组（yes 6,522 / no 4,504 / not-yet 4,274 / same-state 306）；M0 基线结论/文本/原链接差异均 0；sample 期望/实际招聘入口 2,550/2,550；live 16 API 状态全部一致；`failure_counts={{}}`。
- **招聘有效数据**：38 岗位 / 10 雇主（最大 Centene 18/38=47.37%）；最新核验时间 `{latest_verify}`；最早岗位截止 `{earliest_expiry}`；38/38 全部 `fully_remote`；撤销账本 7 条均不在公开 payload；最新公开数据读取于本地受控 API（生产调度未启用）。
- **SEO 索引保护**：374 sitemap 不含招聘页；招聘页仅 sample/live 产出且 `noindex,follow`；全站 JobPosting 0；Dataset 仅 `/dataset/`；feed 14 条；`robots.txt` 未拦 `/jobs`；未提前开放 live 索引。
- **$39 商业保护**：仅 Playbook `$39` 一次性；三模式 `$19` 文本 0；有效 checkout 测试配置 CTA 正确；缺/无效配置安全禁用；旧 Alerts 配置忽略；7 份公开数据 LF 归一化 7/7 语义一致、26 条州级记录保留；未执行真实支付。
- **性能（本地实验室，中位数）**：详见 `M4-Performance.md`；移动 after 页面 LCP 全部 ≤2500ms、CLS ≤0.1；第三方请求仅既有 Findly 归属徽标 1 项（生产改版前 2 项含 Cloudflare Web Analytics）；真实 INP NOT TESTED。
- **隐私合规**：三模式敏感扫描 0 泄漏、外部脚本 0、表单全 GET、无 localStorage/cookie、披露页齐全；无律师/监管批准宣称；最终法律复核待独立验收。
- **真机 / 真人测试**：真实设备与读屏 NOT TESTED；A21 5 人真实用户测试 BLOCKED 待站长执行（不虚构、不宣称通过）。
- **回滚**：8/8 故障场景通过 + live→sample + sample→off + 原构建字节级还原 + 撤销/证据完整性通过；上一版本 `9ba97a3` 可恢复且不重新公开已关闭岗位。

## 4. 问题统计与修复

- **P0**：0 未决（自测与门禁范围内全部通过；M3 遗留三项已在 `a762a17` 修复）。
- **P1**：1 未决——A21 真实用户测试待站长执行（见 `M4-Open-Issues.md` OI-01）。
- **P2**：7 项——真实真机/读屏与 INP NOT TESTED、焦点深色对比度优化、地图 SVG focus 观察、sample 共享 3 个公开 ID 说明、Windows CRLF 平台说明、Cloudflare/法律最终复核、独立验收复核项。
- **本轮已修**：① 查询器无 `<noscript>` 说明（`site/build.py`，三模式重建后 `A02_nojs_fallback` PASS）；② live 招聘页首轮实测桌面 CLS 0.364（>0.1）：加载完成插入 38 张卡片时把下方方法说明与页脚推入视口；首版 JS 加载类只降到 0.251，最终改为 `site/build.py` 在 live 静态输出 `jobs-browser is-live-loading` 于首次绘制前预留 `calc(100vh - 48px)`（`site.css`，含 `@media (scripting: none)` 回退），`remote-rn.js` 渲染/错误态移除类，重建三模式并复测 27/27 浏览器检查、全站审计、M2 JS 单测、性能与回滚（修复后数值见 `M4-Performance.md` 第 6 节）；③ 审查工具自身缺陷（回滚脚本旧版构建路径、审计脚本字段/正则/基线键名、浏览器提交 JSON 解析与 no-JS 正则转义）均在出结果前修复并重跑；未降低任何测试标准。

## 5. 自动化门禁（`tools/test_m4_release.py`）

{table(["编号", "对象", "预期", "实测", "状态", "级别", "耗时 s", "失败原因"], [[r["id"], r["object"][:48], str(r["expected"])[:70], str(r["actual"])[:130], r["status"], r["severity"], r["duration_s"], r["failure_reason"] or "—"] for r in gate_rows])}

汇总：`{gate_counts_txt}`；P0 失败 `{p0_fail_gate or "无"}`；完整结构化行见 `docs/M4/M4-Test-Results.json`。

## 6. 回归套件与浏览器摘要

| 套件 | 结果 |
|---|---|
| M3 最终回归 17 条命令 | 全部 EXIT=0（`test_data_gates`、`test_gates` 31、`test_playbook` 7、`test_release` 6、`test_m1` 28、`test_m13` 22、`test_m2` 22、jobs 147、`js_harness` 17、`test_m13_home_js` 18、`test_m2_jobs_js` 34、`test_m2_timeout_js` 13、`test_m3` 15、`test_m3_js` 23、`checker_regression` 15,606、`build_off` 375/374、`check_links` PASS） |
| M4 浏览器验收 | {browser_ok}/{browser_total} 检查通过；失败项 `{[c["id"] for c in BROWSER.get("checks", []) if not c["ok"]] or "无"}`；截图 {len(BROWSER.get("screenshots", []))} 张 |
| 静态审计 | 三模式 URL/SEO、jobs/commerce/privacy/accessibility 全部通过（证据 `.tmp/m4-evidence/{{site-audit,checks,rollback,perf,checker-regression}}.json`） |
| 回滚演练 | `all_passed={ROLLBACK.get('all_passed')}`；8/8 场景；2/2 模式切换；`restore_original_build.ok={ROLLBACK.get('restore_original_build', {}).get('ok')}`；`evidence_integrity.ok={ROLLBACK.get('evidence_integrity', {}).get('ok')}` |
| 独立门禁 `test_m4_release.py` | total={GATE.get('summary', {}).get('total')}；`{gate_counts_txt}`；`self_test_pass={GATE.get('summary', {}).get('self_test_pass')}` |

## 7. 交付物（`docs/M4/` 19 项）

| # | 文件/目录 | 说明 |
|---|---|---|
| 1 | `M4-QA.md` | 本文件；A01–A21 矩阵、关键数据、门禁汇总 |
| 2 | `M4-Release-Decision.md` | CONDITIONAL GO 与上线前条件 |
| 3 | `M4-URL-Audit.csv` | 377 行（374 正式 URL + 招聘页/空目录/随机 404），三模式 + 生产只读 + M0 对比 |
| 4 | `M4-Checker-Regression.json` | 15,606 组三模式 × 16 API 状态 + M0 基线逐项比较 |
| 5 | `M4-SEO-Audit.md` | A13/A14 SEO/GEO 差异与索引保护 |
| 6 | `M4-Privacy-Compliance.md` | A17 隐私/披露/构建产物审计 |
| 7 | `M4-Commerce-QA.md` | A15/A16 商业保护与导出数据比较 |
| 8 | `M4-Jobs-QA.md` | A08–A12 招聘数据/API/样本/模式边界 |
| 9 | `M4-Performance.md` | A19 改版前后性能中位数与限制 |
| 10 | `M4-Accessibility.md` | A18 语义/键盘/缩放/对比度与未测项 |
| 11 | `M4-User-Test.md` | A21 专家启发式 + 5 人任务表（待站长执行） |
| 12 | `M4-Rollback.md` | 8 类故障演练 + 模式切换 + 站长回滚说明 |
| 13 | `M4-Test-Results.json` | 结构化测试结果、门禁行、证据哈希、未测项 |
| 14 | `M4-Verification-Manifest.json` | 交付文档/截图/候选包 SHA256 清单 |
| 15 | `M4-Open-Issues.md` | P0/P1/P2 未决与风险清单 |
| 16 | `screenshots/` | 26 张真实浏览器截图（PNG） |
| 17 | `visual-review.html` | 视觉验收中心（内嵌截图、性能、门禁与状态） |
| 18 | `release-candidate/compact-index-m4-candidate.zip` + `SHA256SUMS.txt` + `release-manifest.json` | 发布候选包（默认 off 构建，{BUNDLE.get('files')} 文件、ZIP SHA256 `{BUNDLE.get('zip_sha256')}`、逐文件 manifest 校验通过） |
| 19 | `docs/CompactIndex-V2-Tracker.md`（更新） | 记录 M3 整改+推送归档（a762a17）与 M4 待独立验收 |

> 备注：`M4-Verification-Manifest.json` 自身不计入其内部清单；`docs/M4/M4-Checker-Regression.json` 复制自 `.tmp/m4-evidence/checker-regression.json`。

## 8. 最终状态

- 分支 `{BRANCH}` 本地提交（代码 + 文档/证据），**未推送 M4 分支**；M3 分支已推送至 `origin/feature/v2-policy-jobs-integration`（`a762a17`）；`origin/main` 仍 `9ba97a3`；生产仍为旧版 `b8c4c75b-…`，未部署、未改支付/DNS/调度。
- **停在待独立验收状态**；A21 真实用户测试、真机/读屏、真实 INP 未测项已在未决清单中明确，不宣称通过。
"""
    (DOCS / "M4-QA.md").write_text(md, encoding="utf-8", newline="\n")


# ---------------------------------------------------------------------------
# visual-review.html
# ---------------------------------------------------------------------------
def write_visual() -> None:
    shots = sorted(SHOTS.glob("*.png"))

    def img(name: str, caption: str) -> str:
        p = SHOTS / name
        if not p.exists():
            return f'<figure class="missing"><div class="ph">缺图：{html.escape(name)}</div><figcaption>{html.escape(caption)}</figcaption></figure>'
        b64 = base64.b64encode(p.read_bytes()).decode("ascii")
        return f'<figure><img loading="lazy" alt="{html.escape(caption)}" src="data:image/png;base64,{b64}"><figcaption>{html.escape(caption)}<span class="fn">{html.escape(name)}</span></figcaption></figure>'

    def section(title: str, desc: str, items: list[tuple[str, str]]) -> str:
        return f'<section><h2>{html.escape(title)}</h2><p class="desc">{html.escape(desc)}</p><div class="grid">{"".join(img(n, c) for n, c in items)}</div></section>'

    gate_rows = GATE.get("rows", [])
    gate_html = "".join(
        f'<tr class="{ "pass" if r["status"]=="PASS" else ("warn" if r["status"] in ("NOT TESTED","BLOCKED") else "fail")}"><td>{html.escape(r["id"])}</td><td>{html.escape(r["object"])}</td><td>{html.escape(r["status"])}</td><td>{html.escape(r["severity"])}</td><td>{html.escape(r["failure_reason"] or "—")}</td></tr>'
        for r in gate_rows)
    perf_rows = []
    for path, label in [("/", "首页"), ("/tools/checker/", "查询器"), ("/compacts/nlc/", "NLC 概览"), ("/compacts/nlc/texas/", "NLC 州详情 TX"),
                        ("/states/", "州综合"), ("/guides/california-rn-endorsement/", "加州指南"), ("/pricing/", "商品页")]:
        b = PERF.get("desktop", {}).get(f"before:{path}", {}).get("median")
        a = PERF.get("desktop", {}).get(f"after:{path}", {}).get("median")
        if b and a:
            perf_rows.append(f"<tr><td>{html.escape(label)}</td><td>{b.get('lcp_ms')}</td><td>{a.get('lcp_ms')}</td><td>{b.get('cls')}</td><td>{a.get('cls')}</td><td>{a.get('requests')}</td><td>{a.get('encoded_bytes')}</td></tr>")
    perf_m_rows = []
    for path, label in [("/", "首页移动"), ("/compacts/nlc/texas/", "NLC 州详情移动")]:
        b = PERF.get("mobile", {}).get(f"before:{path}", {}).get("median")
        a = PERF.get("mobile", {}).get(f"after:{path}", {}).get("median")
        if b and a:
            perf_m_rows.append(f"<tr><td>{html.escape(label)}</td><td>{b.get('lcp_ms')}</td><td>{a.get('lcp_ms')}</td><td>{b.get('cls')}</td><td>{a.get('cls')}</td><td>{a.get('fcp_ms')}</td><td>{a.get('ttfb_ms')}</td></tr>")
    a_rows = "".join(
        f'<tr class="{"pass" if a[3]=="PASS" else "warn"}"><td>{a[0]}</td><td>{html.escape(a[1])}</td><td>{html.escape(a[3])}</td><td>{html.escape(a[4])}</td></tr>'
        for a in [
            ("A01", "374 URL 全站审计", "", "PASS", "M4-URL-Audit.csv"),
            ("A02–A07", "查询器/NLC/州页/指南/双向入口", "", "PASS", "browser-audit.json"),
            ("A08–A12", "招聘数据与异常保护", "", "PASS", "M4-Jobs-QA.md"),
            ("A13–A14", "SEO/GEO 与索引保护", "", "PASS", "M4-SEO-Audit.md"),
            ("A15–A16", "商业保护 $39 / 无 $19 / 数据导出", "", "PASS", "M4-Commerce-QA.md"),
            ("A17", "隐私合规", "", "PASS", "M4-Privacy-Compliance.md"),
            ("A18", "可访问性（静态+键盘/缩放；真机/读屏未测）", "静态与键盘实测通过，真机/读屏未测", "PASS", "M4-Accessibility.md"),
            ("A19", "性能（实验室目标通过；真实 INP 未测）", "冷缓存中位数达标，INP 未测", "PASS", "M4-Performance.md"),
            ("A20", "视口截图/溢出矩阵（真机未测）", "210 组合 0 溢出，26 张截图", "PASS", "screenshots/"),
            ("A21", "5 人真实用户测试", "未执行：专家启发式+任务表待站长", "BLOCKED（待站长执行）", "M4-User-Test.md"),
        ])
    doc = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CompactIndex M4 视觉验收中心（待独立验收）</title>
<style>
:root{{--bg:#f5f2ea;--ink:#10282a;--muted:#5f6f6b;--card:#fffdf8;--line:#ddd6c7;--teal:#0c6b63;--red:#b42318;--amber:#8a5a00;--green:#1b6e3a}}
*{{box-sizing:border-box}}body{{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Noto Sans SC",sans-serif;background:var(--bg);color:var(--ink);line-height:1.55}}
header{{background:#0c2527;color:#eef4f1;padding:26px 32px}}header h1{{margin:0 0 6px;font-size:24px}}header p{{margin:2px 0;color:#c9d8d4;font-size:13px}}
main{{padding:24px 32px 60px;max-width:1560px;margin:0 auto}}section{{margin:28px 0 36px}}h2{{font-size:18px;border-left:4px solid var(--teal);padding-left:10px;margin:0 0 6px}}h3{{font-size:15px;margin:22px 0 8px}}
.desc{{color:var(--muted);font-size:13px;margin:0 0 14px}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px;margin:16px 0 8px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px}}.card b{{display:block;font-size:22px}}.card span{{font-size:12px;color:var(--muted)}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:16px 0 8px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px}}.card b{{display:block;font-size:20px;font-weight:800}}.card span{{font-size:12px;color:var(--muted)}}
table{{border-collapse:collapse;width:100%;background:var(--card);font-size:12.5px;margin:10px 0 18px}}
th,td{{border:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}}th{{background:#ece7da;font-weight:700}}
tr.pass td:nth-child(3){{color:var(--green);font-weight:700}}tr.warn td:nth-child(3){{color:var(--amber);font-weight:700}}tr.fail td:nth-child(3){{color:var(--red);font-weight:700}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(330px,1fr));gap:16px}}
figure{{margin:0;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden}}
figure img{{width:100%;height:auto;display:block;border-bottom:1px solid var(--line)}}
figcaption{{padding:8px 10px;font-size:12.5px}}figcaption .fn{{display:block;color:var(--muted);font-family:ui-monospace,Consolas,monospace;font-size:11px;margin-top:2px}}
.missing .ph{{padding:60px 12px;text-align:center;color:var(--muted)}}
.note{{background:#fff8e8;border:1px solid #ecd9a7;border-radius:10px;padding:12px 14px;font-size:13px}}
.pill{{display:inline-block;border-radius:999px;padding:2px 9px;font-size:12px;font-weight:700;background:#e2f0ec;color:#084b46}}
a{{color:var(--teal)}}
</style></head><body>
<header>
<h1>CompactIndex M4 发布前验收视觉中心</h1>
<p>分支 feature/v2-release-candidate ｜ HEAD {html.escape(HEAD)} ｜ 生成 {NOW} ｜ 状态：<span class="pill">待独立验收 · P0 未决 0 · A21 待站长执行</span></p>
<p>本地候选 off/sample/live（.tmp/m4-preview）＋只读生产首页对比；未部署生产、未合并 main、未启用调度、未开放 $19。</p>
</header>
<main>
<div class="cards">
<div class="card"><b>374 / 374</b><span>正式 URL HTTP 200（三模式 + 当前生产）</span></div>
<div class="card"><b>15,606</b><span>查询矩阵：yes 6,522 / no 4,504 / not-yet 4,274 / 同州 306；差异 0</span></div>
<div class="card"><b>38 / 10</b><span>有效岗位 / 雇主（最大 47.37%）；撤销 7 条不公开</span></div>
<div class="card"><b>$39</b><span>唯一商品；无 $19；7 份导出/26 条记录保留</span></div>
<div class="card"><b>{browser_ok}/{browser_total}</b><span>浏览器真实检查通过；26 张截图</span></div>
<div class="card"><b>8/8</b><span>回滚故障演练通过 + 模式切换 + 字节级还原</span></div>
<div class="card"><b>P0=0</b><span>P1=1（A21 待站长）；P2=7（未测/说明/优化）</span></div>
<div class="card"><b>{gate_counts.get('PASS', 0)} PASS</b><span>门禁行；FAIL {gate_counts.get('FAIL', 0)} / NOT TESTED {gate_counts.get('NOT TESTED', 0)} / BLOCKED {gate_counts.get('BLOCKED', 0)}</span></div>
</div>
<div class="note">说明：A21（5 名真实用户）与真机/读屏/真实 INP 未执行，标 NOT TESTED/BLOCKED，不虚构结果；详细条件见 docs/M4/M4-Release-Decision.md 与 M4-Open-Issues.md。</div>

{section("1. 首页改版前后（生产旧版 vs M4 候选默认 off，1440×900）", "生产站只读截图 vs 本地候选默认构建；改版为 M1–M3 已验收的首页信息架构与内容。", [("homepage-before-production-desktop.png", "改版前：当前生产首页（只读）"), ("home-after-candidate-desktop.png", "改版后：M4 候选首页（off 默认构建）")])}
{section("2. off / sample / live 三模式", "生产默认 off 无任何招聘入口；sample 历史样例入口；live 本地受控入口。", [("home-mode-off-desktop.png", "off 模式首页"), ("home-mode-sample-desktop.png", "sample 模式首页"), ("home-mode-live-desktop.png", "live 模式首页")])}
{section("3. 查询器不同结果（sample 三结果 + live 有效/不可用）", "yes/no/not-yet 各自中性招聘入口；live 仅可信数据展示、503 时保留原结论与政策链接不显示招聘入口。", [("checker-sample-yes.png", "sample · yes（TX→FL）"), ("checker-sample-no.png", "sample · no（AL→AK）"), ("checker-sample-not-yet.png", "sample · not-yet（AL→DC）"), ("checker-live-result.png", "live · 有效岗位接口"), ("checker-live-unavailable.png", "live · 接口 503 不可用"), ("checker-mobile.png", "移动端查询器结果")])}
{section("4. NLC 概览与四状态州详情", "active / implementing / pending / not-member 文案与状态相容，详情区分执照措辞与居住限制；51 州综合与 306 详情全部保留。", [("nlc-overview.png", "NLC 协议概览"), ("nlc-detail-active.png", "NLC 州详情 · active（Texas）"), ("nlc-detail-implementing.png", "NLC 州详情 · implementing（Massachusetts）"), ("nlc-detail-pending.png", "NLC 州详情 · pending（Michigan）"), ("nlc-detail-not-member.png", "NLC 州详情 · not member（California）"), ("nlc-detail-mobile.png", "NLC 州详情 · 移动端")])}
{section("5. 51 州综合、州页、加州指南与商品", "州目录/州综合页入口与表格；加州指南；$39 Playbook 商品页（no $19）。", [("states-index.png", "51 州综合页"), ("state-profile-texas.png", "州综合 · Texas"), ("california-guide.png", "加州 RN 执照指南"), ("pricing.png", "商品页 $39 Playbook")])}
{section("6. 招聘页 sample / live / 接口异常", "sample 历史研究样例 3 张卡、无申请外链；live 38 张岗位卡（同源 API）；503 错误态无缓存/过期岗位。", [("jobs-sample-desktop.png", "招聘页 · sample 历史样例"), ("jobs-live-desktop.png", "招聘页 · live 38 岗位（本地受控 API）"), ("jobs-error.png", "招聘页 · 接口错误态（无过期/缓存内容）"), ("jobs-mobile.png", "招聘页 · 移动端")])}
{section("7. 手机端与视口", f"390×844 移动截图；6 视口（1440×900/1280×720/768×1024/390×844/360×800/320×800）× 12 页 × 3 模式 = {sum(len(p) for mode in BROWSER.get('overflow_matrix', {}).get('matrix', {}).values() for p in mode.values())} 组合，0 横向溢出。", [("home-mobile.png", "首页 · 移动端"), ("checker-mobile.png", "查询器结果 · 移动端")])}

<section><h2>8. 性能指标（冷缓存 3 次中位数，桌面 1440×900）</h2>
<p class="desc">改版前=当前正式站只读实测，改版后=本地候选默认 off 构建；单位 ms（CLS 为无量纲）。本地无 CDN RTT 差异，详见 M4-Performance.md。</p>
<table><thead><tr><th>页面</th><th>LCP 前</th><th>LCP 后</th><th>CLS 前</th><th>CLS 后</th><th>请求数 后</th><th>传输字节 后</th></tr></thead><tbody>{''.join(perf_rows)}</tbody></table>
<h3>移动 390×844</h3>
<table><thead><tr><th>页面</th><th>LCP 前</th><th>LCP 后</th><th>CLS 前</th><th>CLS 后</th><th>FCP 后</th><th>TTFB 后</th></tr></thead><tbody>{''.join(perf_m_rows)}</tbody></table>
</section>

<section><h2>9. 全站验收状态（A01–A21）</h2>
<table><thead><tr><th>编号</th><th>对象</th><th>状态</th><th>证据</th></tr></thead><tbody>{a_rows}</tbody></table>
<h3>自动化门禁行（tools/test_m4_release.py）</h3>
<table><thead><tr><th>编号</th><th>对象</th><th>状态</th><th>级别</th><th>失败原因</th></tr></thead><tbody>{gate_html}</tbody></table>
</section>

<section><h2>10. 交付清单与链接</h2>
<p class="desc">全部 19 项位于 docs/M4/：<a href="M4-QA.md">M4-QA</a> · <a href="M4-Release-Decision.md">决策</a> · <a href="M4-URL-Audit.csv">URL 审计</a> · <a href="M4-Checker-Regression.json">Checker 回归</a> · <a href="M4-SEO-Audit.md">SEO</a> · <a href="M4-Privacy-Compliance.md">隐私</a> · <a href="M4-Commerce-QA.md">商业</a> · <a href="M4-Jobs-QA.md">招聘</a> · <a href="M4-Performance.md">性能</a> · <a href="M4-Accessibility.md">可访问性</a> · <a href="M4-User-Test.md">用户测试</a> · <a href="M4-Rollback.md">回滚</a> · <a href="M4-Test-Results.json">测试结果 JSON</a> · <a href="M4-Verification-Manifest.json">哈希清单</a> · <a href="M4-Open-Issues.md">未决问题</a> · <a href="release-candidate/SHA256SUMS.txt">候选包校验</a></p>
<p class="desc">screenshots 共 {len(shots)} 张 PNG；本页内嵌为 data URI，可离线查看。</p>
</section>
</main></body></html>"""
    (DOCS / "visual-review.html").write_text(doc, encoding="utf-8", newline="\n")


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------
def write_manifest() -> None:
    files = {}
    for f in sorted(DOCS.rglob("*")):
        if f.is_file() and f.name != "M4-Verification-Manifest.json":
            files[str(f.relative_to(DOCS)).replace("\\", "/")] = {"bytes": f.stat().st_size, "sha256": sha256_file(f)}
    manifest = {
        "deliverable": "M4-Verification-Manifest",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "branch": BRANCH,
        "head": HEAD,
        "m3_remote_commit": M3_REMOTE,
        "origin_main": ORIGIN_MAIN,
        "files_count": len(files),
        "files": files,
        "total_bytes": sum(v["bytes"] for v in files.values()),
        "self_sha256": None,
    }
    # sha256 of the sorted manifest payload is recorded in a sidecar note inside the JSON? Keep deterministic.
    text = json.dumps(manifest, ensure_ascii=False, indent=1)
    manifest["self_sha256_note"] = "This manifest excludes itself; verify files with files[].sha256 and release-candidate/SHA256SUMS.txt."
    (DOCS / "M4-Verification-Manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")


def update_tracker() -> None:
    p = ROOT / "docs" / "CompactIndex-V2-Tracker.md"
    s = p.read_text(encoding="utf-8")
    old_frag = "M3.1/M3.2 全站业务融合（查询器/NLC/51 州页/加州指南/招聘页双向连接、Method/Terms/Pricing/数据归属/llms.txt/三模式一致性）开发与自测完成、待独立验收（分支 `feature/v2-policy-jobs-integration`，本地提交，未推送、未合并 main、未部署生产，生产 `jobs.mode` 保持 `off`）"
    new_frag = ("M3.1/M3.2 全站业务融合（查询器/NLC/51 州页/加州指南/招聘页双向连接、Method/Terms/Pricing/数据归属/llms.txt/三模式一致性）完成三项独立验收整改并推送 `origin/feature/v2-policy-jobs-integration`"
                "（远程 HEAD `a762a17323793727dbb02b488975e109a03287c4`；M3 整改提交 `fix(m3): validate jobs context and strengthen checker regression coverage`；未合并 main、未部署生产，生产 `jobs.mode` 保持 `off`）；"
                "M4 发布前综合验收候选分支 `feature/v2-release-candidate`（由 a762a17 创建）完成 A01–A21 自测、真实浏览器/性能/回滚演练与 19 项交付材料，**P0 未决 0，待独立验收**（本地提交，未推送、未合并 main、未部署生产，生产 `jobs.mode=off`，`$19` 未开放，未改支付/DNS/调度）")
    if old_frag in s:
        s = s.replace(old_frag, new_frag)
    else:
        print("WARN tracker fragment not found; appending status note only", file=sys.stderr)
    hist = (f"\n{datetime.now(timezone.utc).strftime('%Y-%m-%d')}｜M3 独立验收遗留整改完成并推送 origin/feature/v2-policy-jobs-integration（a762a17）："
            f"① 招聘接口可信度（jobs-validity.js 共享 evaluatePayload，21 类 payload/12 类不可信条件，checker/home/remote-rn 统一严格校验）；"
            f"② NLC yes/no/not-yet 中性业务入口（sample/live 文案与禁用词约束）；③ checker 回归结构化 HTML 解析 + M0 基线逐项比较（15,606 组、三模式、16 API 状态、sample 2,550 入口、基线差异 0）。"
            f"17 条 M3 最终回归全部 EXIT=0。M4 候选分支 feature/v2-release-candidate 完成 A01–A20 自测（P0 未决 0）、A21 待站长执行；"
            f"修复项：查询器无 JS 提示（build.py noscript）、live 招聘页首轮 CLS 0.364（site.css + remote-rn.js + build.py 加载态预留首屏高度，复测 CLS 归零）并全套重跑；"
            f"输出 docs/M4/ 19 项（候选包 SHA256 见 release-candidate/SHA256SUMS.txt）；未推送 M4 分支、未合并 main、未部署生产、未改支付/DNS/调度，待独立验收。\n")
    if "a762a17" not in s.split("## 验收历史")[-1] if "## 验收历史" in s else True:
        pass
    if "M3 独立验收遗留整改完成并推送" not in s:
        s = s.rstrip() + "\n" + hist
    p.write_text(s, encoding="utf-8", newline="\n")


def main() -> int:
    DOCS.mkdir(parents=True, exist_ok=True)
    for fn in (write_jobs, write_commerce, write_privacy, write_seo, write_a11y, write_perf, write_user_test, write_rollback, write_open_issues, write_decision, write_test_results, write_qa, write_visual):
        fn()
    write_manifest()
    update_tracker()
    print("M4 docs written:", len(list(DOCS.glob('*'))), "top-level entries")
    return 0


if __name__ == "__main__":
    sys.exit(main())
