# M4 招聘数据与异常保护验收（A08–A12）

- 生成时间：2026-12-18T15:08:56Z（UTC）；候选分支 `feature/v2-release-candidate` HEAD `8c596c7899c06b6cb906cd688acaa53ffa860e61`。
- 范围：仅读取 `data/jobs/` 公开发布数据与本地同源 API；未启用生产调度、未修改 `data/jobs/published` 或 `store`、未部署、未执行真实支付/外发。
- 结论：🟢 本地自测通过（P0=0）；独立验收待复核。

## 1. 公开数据合同（A08 / A11 / A12）

| 检查项 | 预期 | 实测 | 结果 |
|---|---|---|---|
| 顶层字段 | 仅 `generated_at, valid_until, status, total, employer_count, jobs` | `['employer_count', 'generated_at', 'jobs', 'status', 'total', 'valid_until']`（完全一致：True） | 🟢 |
| status | `ok` | `ok` | 🟢 |
| 岗位数 / 雇主数 | `total == len(jobs)`、`employer_count == 去重雇主数` | 38 / 38 岗位；10 / 10 雇主 | 🟢 |
| 雇主分布 | 单家占比 ≤60%（B01 复核参考） | 最大 `centene` 18/38 = 47.37%；10 家：centene, cvs, elevance, highmark, imagine360, includedhealth, magellan, oscar, pointc, uhg | 🟢 |
| 来源与身份字段 | 每岗位 `employer_id, employer_name, source_job_id, title, canonical_url, apply_url, remote_type, valid_until, last_verified_at, compact_rule, compact_preferred` 存在且非空 | 缺失 `[]`；`source_job_id` 重复：False | 🟢 |
| 官方链接 | `canonical_url`、`apply_url` 均为 `https://` 合法地址 | True | 🟢 |
| 公开字段白名单 | 36 项公开字段；无 `_evidence`/内部备注/原始负载 | 字段数 36；泄漏键 `[]` | 🟢 |
| 远程类型 | 仅 `fully_remote` 计入公开发布 | `['fully_remote']` | 🟢 |
| 有效期 | `valid_until > generated_at`，TTL ≤48h；当前（2026-12-18T15:08:56Z）仍在有效期内 | generated_at `2026-12-18T12:00:18Z`；valid_until `2026-12-20T04:32:21Z`；TTL 40.53h；已生成 2.92h；still_valid=True | 🟢 |
| 最新核验时间 | 岗位 `last_verified_at` 不晚于当前时间 +5min 时钟偏移 | 最新 `2026-12-18T04:40:56Z`；最早过期 `2026-12-20T04:32:21Z` | 🟢 |
| compact 规则分布 | `accepted / preferred / unclear` 等分区，不混淆 `preferred` 与 `accepted` | {"unclear": 12, "accepted": 22, "required": 4}；`compact_preferred=true` 2 条（与 accepted 独立字段） | 🟢 |

## 2. 同源 API 行为（读取时按 store + 撤销账本 + 当前时间重算）

| 场景 | HTTP | payload.status | total | jobs | Cache-Control |
|---|---|---|---|---|---|
| 实时正常请求（2026-12-18T14:00:00Z，store+ledger+now） | 200 | ok | 38 | 38 | public, max-age=30, must-revalidate |
| 合法零供给（mode=empty） | 200 | empty | 0 | 0 | public, max-age=0, must-revalidate |
| 接口错误（mode=error） | 503 | unavailable | 0 | 0 | no-store |
| 超过 48h 核验 TTL（2026-12-20T12:01:18Z） | 200 | empty | 0 | 0 | public, max-age=0, must-revalidate |
| 首条岗位 valid_until 之后（2026-12-20T06:00:00Z，其余岗位各自 valid_until 仍有效） | 200 | ok | 37 | 37 | public, max-age=13, must-revalidate |

- `normal` 返回 38 条有效岗位，缓存 30 秒（≤最近到期剩余时间，must-revalidate）。
- `mode_empty` 合法零供给：`status=empty, total=0, jobs=[]`，不暗示在招岗位。
- `mode_error` 返回 503 + `status=unavailable` + `Cache-Control: no-store`。
- 超过 48h TTL 后接口自动清空（`total=0, jobs=0`），不恢复旧快照中的过期岗位。
- 首条岗位 `valid_until`（最早截止）之后仅剩各自仍有效的 37 条，说明逐岗位截止时间独立生效、不是整包粗暴失效。

## 3. Store 与撤销记录（A09 / A11）

| 项目 | 实测 |
|---|---|
| trusted store | `data/jobs/store/jobs.json`：492 条记录，状态分布 {"verified": 38, "pending": 84, "closed": 1, "expired": 2, "rejected": 367} |
| 撤销账本 | `data/jobs/published/revocations.json`，version 1，revoked 7，restored 0 |
| 撤销岗位仍公开 | `[]`（应为空） |
| 样本撤销键（前 5） | `centene:1678861, centene:1680106, corvel:corvel-TELEP012169, elevance:JR213408, elevance:JR213722` 等 |

- 证据：`.tmp/m4-evidence/checks.json`、`.tmp/m4-evidence/rollback.json`。回滚演练逐字节确认 `data/jobs/published/remote-rn.json`、`revocations.json`、`store/jobs.json`、`sources.json` 在演练前后哈希不变；`tools/test_m3_js.js` C13/C14 覆盖 21 类 payload 信任与 12 类不可信条件（含 503、超时、迟到响应、空对象、全过期、未来核验时间、坏 total、非法申请链接）。

## 4. 样本与真实分离（A08 / A09）

| 检查项 | 实测 | 结果 |
|---|---|---|
| 样本日期 / 数量 | `sample_date=2026-12-18`；3 条历史研究样例 | 🟢 |
| 样本页标签 | 含 `Historical research examples`、`December 18, 2026`；招聘页 sample 3 张卡片（浏览器 A09：3 cards / historical=true / applyLinks=0） | 🟢 |
| 样本页无实时控件 | `sample_page_has_apply_or_api=False`；浏览器确认 sample 页无 `data-external` 申请链接 | 🟢 |
| 样本字段 | 18 项（allowed_residence_states, compact_preferred, compact_rule, employer_id, employer_name, last_verified_at, license_evidence_short, preferred_experience, required_experience, residence_rule, role_family, shift_text, source_job_id, specialty, specified_licenses, title, weekend_rule, work_timezone）；无内部证据键 | 🟢 |
| 与 live 的关系（说明） | 3 条样例是发布日期为 2026-12-18 的公开岗位历史快照，与当前 live 数据存在 3 个相同 `source_job_id`（1676761, J289852, R00000071650）；sample 页仅嵌入样例字段、无申请链接、无 `/api/jobs/remote-rn` 引用；live 数据只经同源 API 在运行时读取 | 🟡 记录说明（非缺陷，公开数据） |
| live 不进入静态构建 | `live_ids_embedded_in_dist`：off `[]`；live `[]`；sample 页面中的 3 个 ID 即上述公开样例 | 🟢 |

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

- 浏览器检查：| 编号 | 结果 | 摘要 |
|---|---|---|
| A08_off_home_no_jobs | PASS | {"jobsLinks": 0, "mode": null} |
| A09_sample_home | PASS | {"jobsLinks": 4, "mode": "sample"} |
| A10_live_home_api_ok | PASS | {"jobsLinks": 4, "mode": "live"} |
| A08_live_checker_valid | PASS | {"type": "yes", "jobsCount": 1, "jobsMode": "live", "containerContext": "live", "jobsAnchors": [{"href": "/jobs/remote-r |
| A08_live_checker_unavailable | PASS | {"type": "yes", "jobsCount": 0, "containerContext": "unavailable", "jobsText": "", "policy_links": 3} |
| A09_jobs_sample_page | PASS | {"cards": 3, "historical": true, "liveBtn": true, "applyLinks": 0} |
| A10_jobs_live_page | PASS | {"cards": 38, "external": 74, "status": "", "liveRoot": true, "bodyHas38": true} |
| A10_jobs_error_no_stale | PASS | {"cards": 0, "external": 0, "text": "We couldn't refresh these listings. The listings feed returned an error, so no cach |
- 15,606 组查询器回归（三模式 × 16 API 状态）：`jobs_sample_entries=2550`（期望 2550）、`live_states_tested=16`、`live_mismatches=0`、`failure_counts={}`。
- `node tools/test_m3_js.js` 23/23 通过（`.tmp/m4-evidence/test_m3_js_final.json`）。

## 7. 未测项与边界

- 🟡 真实生产 API 托管函数未部署（M4 验收阶段不部署）；接口行为通过本地 `serve_m13` + `public_api.public_response`（真实过滤逻辑与真实 store/ledger）验证，非静态 JSON 模拟。
- 🟡 独立验收人需复核 live 模式上线前置条件（调度、托管函数、sources 许可、运维）不在本轮授权内。
