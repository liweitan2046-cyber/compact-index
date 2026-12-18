# M2.1 数据层与公开字段契约

- 分支：`feature/v2-remote-rn-jobs`（基线 `e8dfaf2`）
- 范围：复用 M5.1/M5.1.1 数据系统（`data/jobs/store` → `tools/jobs/publish.py` → `data/jobs/published` → `tools/jobs/public_api.py` 读时接口），**未新增第二套采集系统**；仅按 M2.1 要求扩展明确、公开安全的业务字段并保留兼容
- 相关文件：`data/jobs/config.json`、`tools/jobs/publish.py`（`public_job`）、`tools/jobs/public_api.py`、`data/jobs/samples.json`、`site/build.py`、`site/static/jobs/remote-rn.js`、`tools/jobs/tests/test_m2_public_fields.py`、`tools/test_m2.py`、`tools/test_m2_jobs_js.js`

## 1. 数据流

```
data/jobs/store/jobs.json（492 条：verified 38 / pending 84 / rejected 367 / expired 2 / closed 1）
  └─ publish.publish()  （字段校验、主机白名单、撤销账本、只投影 public_fields）
       ├─ data/jobs/published/remote-rn.json   （38 条 verified，10 家雇主）
       └─ 读时 public_api.public_response(now)  （effective_status、48h TTL、截止时间、撤销账本、动态缓存头）
            └─ GET /api/jobs/remote-rn
                 ├─ 首页 home-jobs.js（live 区块，最多 3 条不同雇主）
                 └─ /jobs/remote-rn/ remote-rn.js（全部有效岗位 + 筛选）
data/jobs/samples.json（3 条 dated research examples）→ sample 模式静态 HTML 与嵌入 JSON
```

- `off`：不构建 `/jobs/remote-rn/`、不输出任何岗位数据或脚本。
- `sample`：使用 `data/jobs/samples.json` 的 3 条历史研究示例，静态 HTML 可读，带核验日期与「Historical research examples, not live openings.」。
- `live`：静态 HTML 不含岗位数据；运行时请求同源 `/api/jobs/remote-rn`，按浏览器时钟复核有效期。

## 2. 公开字段（`public_fields`，30 项）

`data/jobs/config.json` 的 `public_fields` 为唯一白名单，`publish.public_job` 与 `public_api` 只输出这些键；`test_m2.test_10` 与 `test_m2_jobs_js` R01 断言真实 38 条岗位的键集合与白名单完全一致。

| # | 字段 | 类型/取值 | 来源与说明 |
|---|---|---|---|
| 1 | `employer_id` | string | 内部稳定雇主 ID（如 `centene`、`uhg`），用于去重与排序 |
| 2 | `employer_name` | string（≤120） | 雇主公开名称 |
| 3 | `source_job_id` | string | 雇主招聘系统中的岗位 ID（如 `104451018096`） |
| 4 | `title` | string（≤200） | 雇主原始职位名 |
| 5 | `role_family` | `case_management` / `utilization_review` / `telephone_triage` | 按职位内容分类（覆盖三类远程 RN 岗位） |
| 6 | `canonical_url` | https URL | 雇主官方招聘页（主机白名单校验） |
| 7 | `apply_url` | https URL | 已核验的官方申请入口（主机白名单校验；不代投） |
| 8 | `remote_type` | string（公开数据均为 `fully_remote`） | 仅纳入明确 fully remote 且接受 RN 的岗位 |
| 9 | `compact_rule` | `required` / `accepted` / `not_accepted` / `unclear` | 雇主原文对 Compact（多州执照）的措辞分类 |
| 10 | `compact_preferred` | boolean | 雇主是否将 Compact 写为「preferred（优先）」而非硬性要求 |
| 11 | `license_evidence_short` | string（短引，≤约 240） | 雇主执照措辞原文短引（来自内部 `license_text`） |
| 12 | `specified_licenses` | string（≤240） | 雇主明确列出的执照/州（如 `RN Compact License OR Texas RN license`） |
| 13 | `residence_rule` | `required_in_state` / `restricted_states` / `restricted_to_posting_locations` / `not_stated` | 居住/州限制分类；`not_stated` 表示未公开，不推断 |
| 14 | `allowed_residence_states` | string（≤240，可空） | 雇主公开的居住/州范围原文（州代码、`All U.S. states except …`、NLC 等） |
| 15 | `work_timezone` | string（≤120，可为 `not stated`） | 雇主公开的工作时区 |
| 16 | `shift_text` | string（≤240，可为 `not stated`） | 雇主公开的班次描述 |
| 17 | `weekend_rule` | `required` / `explicitly_free` / `unclear` | 周末要求分类；`explicitly_free` 必须来自雇主明确措辞 |
| 18 | `required_experience` | string（≤240，可为 `unknown`） | 雇主公开的最低经验原文 |
| 19 | `preferred_experience` | string（≤240，可为 `unknown`） | 雇主公开的优先经验原文 |
| 20 | `specialty` | string（≤160） | 专科/职能描述（来自雇主文本） |
| 21 | `travel` | string（≤160，可为 `not stated`） | 差旅要求原文/摘要 |
| 22 | `salary_text` | string（≤160，可为 `unknown`） | 雇主公开的薪资原文；不存在时前端不展示估算 |
| 23 | `posted_at` | date（`YYYY-MM-DD`） | 雇主原始发布日期（与核验时间严格区分） |
| 24 | `last_verified_at` | UTC ISO 时间 | 最近一次对照雇主官方页与申请入口的核验时间 |
| 25 | `valid_until` | UTC ISO 时间 | 读时计算的失效时间（`min(last_verified_at + 48h, expires_at)`） |
| 26 | `location_label` | string（≤120） | **M2 新增**：雇主原始地点标签（如 `Remote-TX`、`Remote - Louisiana (Shreveport / Baton Rouge listed)`）；仅作原始标签展示，不当作居住要求 |
| 27 | `remote_evidence_short` | string（≤200） | **M2 新增**：证明远程工作的原文短引（来自内部 `remote_evidence`） |
| 28 | `rn_evidence_short` | string（≤200） | **M2 新增**：证明接受 RN 的原文短引（来自内部 `rn_license_evidence`，回退 `license_text`） |
| 29 | `patient_states` | string（≤160，真实数据全部 `unknown`） | **M2 新增**：雇主公开的患者所在州范围；未公开显示 `Not stated` |
| 30 | `compact_conflict` | boolean | **M2 新增**：执照措辞是否自相矛盾（内部 `conflict` 非空即 true）；仅输出布尔值，内部冲突原文保持私有 |

兼容性：M5.1.1 的 25 个既有字段名称、类型与语义全部保留；新增 5 个字段为追加式白名单扩展，`public_api` 与 legacy 快照模式均保留这些字段（`test_m2_public_fields.py` test_04/test_05）。

## 3. 内部字段与禁止公开项

`forbidden_public_keys`（25 项）：`review_reason`、`reviewed_at`、`reviewed_by`、`evidence_path`、`evidence_paths`、`live_evidence_paths`、`source_http_status`、`apply_http_status`、`fallback_http_status`、`verification_errors`、`change_history`、`pending_reason_codes`、`pending_reasons`、`qa_failed_checks`、`conflict`、`current_text`、`raw_text`、`notes`、`operator`、`source_site_key`、`first_seen_at`、`last_seen_at`、`content_hash`。

内部 store 中存在但**永不进入公开包**的字段（示例）：`verification_method`（如 `live_web`）、`checks`、`evaluation_details`、`annotations`、`derived_compact`、`compact_license_evidence`、`raw_location`、`allowed_hosts`、`evidence_fetched_at`、`qa_01_1_status`、`identity_match` 等。

保护措施：

- `publish.public_job` 白名单投影（非黑名单删除），新增内部字段默认不公开。
- `compact_conflict` 只输出布尔值，原始 `conflict` 文本不公开。
- 公开数据与页面不含原始网页全文/HTML、内部审核记录、HTTP 日志、系统盘符路径、个人敏感数据或凭据（`test_m2.test_10/15`、`test_m2_jobs_js` R01、`test_m2_public_fields.py` test_06 断言 `verification_method`、`evidence_path`、`review_reason`、`notes`、`live_web`、`research/rn-supply`、`codex`、`C:\`、`http://` 均不出现）。
- 前端所有文本用 `createElement`/`textContent` 渲染，无 `innerHTML`；外链仅允许 `https` 且 `rel="noopener noreferrer nofollow"`。

## 4. 执照规则（M2.1）

### 4.1 内部存储分类

- `compact_rule`：`required`（必须持 Compact/多州执照）、`accepted`（接受 Compact，也可用州照等）、`not_accepted`（明确不接受）、`unclear`（未明确或措辞模糊）。
- `compact_preferred`：雇主将 Compact 列为 preferred（优先）时单独记录；**不得**因 `compact_preferred=true` 把规则改成 `required`。
- `conflict`：执照措辞内部矛盾时记录原文（私有）；公开仅 `compact_conflict=true`。
- `specified_licenses`：雇主明确列出的执照/州文本。
- `license_evidence_short`：执照措辞原文短引；`rn_evidence_short`：RN 资格短引。

### 4.2 前端互斥筛选桶（`licenseBucket`）

优先级：`compact_conflict` → `conflict`；`compact_rule=required` → `required`；`compact_preferred=true` → `preferred`；`compact_rule=accepted` → `accepted`；`compact_rule=not_accepted` → `not_accepted`；其余 → `unclear`。

真实数据分布：

| 互斥桶 | 数量 | 说明 |
|---|---|---|
| required | 4 | Compact license required |
| accepted | 21 | Compact license accepted（不含 preferred） |
| preferred | 2 | `1676761`（内部 rule=accepted + preferred）与 `JR212506`（rule=unclear + preferred） |
| unclear | 11 | Compact wording unclear（含内部 `unclear` 中未标 preferred 的 11 条） |
| conflict | 0 | 真实数据无冲突；UI 与测试已覆盖合成冲突场景 |

- Preferred 在界面显示为 `Compact license preferred`，详情明确「Yes — preferred, not required」，绝不显示为 required；筛选 `Compact accepted` 或 `Compact required` 均不会包含 preferred 岗位（`test_m2_jobs_js` R03/R16）。
- `conflict` 标签为「License wording conflicts — verify with employer」，不匹配 accepted/required。

## 5. 居住/州、时区、周末、经验、薪资规则

| 维度 | 存储取值 | 前端桶/展示 | 关键约束 |
|---|---|---|---|
| 居住 | `required_in_state` / `restricted_states` / `restricted_to_posting_locations` / `not_stated` | 同值；展示 `Must live in: …` / `Restricted to: …` / `Near posted locations: …` / `Not stated` | `not_stated` 不匹配任何州筛选；`location_label` 仅作原始标签展示，不推断居住要求；`allowedStatesFor` 支持 explicit 州代码、`all_except`（`All U.S. states except …`）、`nlc`（NLC 成员州，来自 40 个 active 成员州），NLC 成员州不推断雇主接受 Compact |
| 时区 | `work_timezone` 原文 | 桶：eastern / central / pacific / mountain / multiple / other / not_stated | `isUnknown` 判为 not_stated；真实数据 mountain=0 不展示该选项 |
| 周末 | `required` / `explicitly_free` / `unclear` | 桶：required / no_weekends / not_stated；文案 `Weekend availability required` / `No weekends required (stated in the posting)` / `Not stated` | `unclear` 视为 Not stated，不混入 no_weekends；`explicitly_free` 必须雇主明确措辞 |
| 经验 | `required_experience` 原文 | `minYears` 取文中最高年限下界；桶 le1 / y2_4 / y5plus / not_stated | 未知不匹配数值筛选；`2–4 years`→2、`5+ years`→5、无年数→null；不猜测 |
| 薪资 | `salary_text` 原文 | 仅存在时展示原文；`unknown` 显示 `Not publicly stated by the employer.` | 不估算；真实 38 条中 32 条有公开薪资文本、6 条未公开 |
| 患者州 | `patient_states` | 原文或 `Not stated` | 真实数据全部 `unknown`（38 条），界面显示 Not stated 并生成对应问题 |
| 差旅 | `travel` | 原文或 `Not stated` | 真实 29 条未公开 |
| 来源 | `last_verified_at` / `valid_until` / `canonical_url` / `apply_url` | 核验日期、官方链接 | 至少具备唯一 ID（`employer_id`+`source_job_id`）、雇主、官方页、已核验申请入口、最近核验时间、有效截止、RN 依据、远程依据、执照原文短引；来源与核验方法见页面 `/method/` 链接 |
| 未知 | `not stated` / `unknown` / 空 / `n/a` | `Not stated` | `isUnknown` 不把 `"none"` 视为未知（避免差旅等明确「None」被误判） |

## 6. 来源与核验

- 来源：雇主官方招聘页与授权申请系统；每条岗位保留 `canonical_url`、`apply_url`（主机白名单校验）、`last_verified_at`、`valid_until`、`posted_at`、`license_evidence_short`、`remote_evidence_short`、`rn_evidence_short`。
- 纳入条件：明确 fully remote、接受 RN、身份与正文一致、未关闭未到期、官方页与申请入口可达并经人工核实。
- 有效期：`valid_until = min(last_verified_at + 48h, expires_at)`；`now >= valid_until` 即失效；雇主关闭、pending、rejected、expired、archived 一律不公开。
- 撤销：`revocations.json` 账本；历史回滚经当前 store 过滤，已关闭岗位不复活（`test_m2.test_12`）。
- 页面「How these listings are checked」与 `/method/` 说明来源、复核频率（48 小时、5 分钟刷新）、措辞边界与不代投声明。

## 7. 契约测试

| 测试 | 内容 | 结果 |
|---|---|---|
| `tools/jobs/tests/test_m2_public_fields.py`（6 项） | 新字段在白名单且不在禁止表、只投影白名单、`compact_conflict` 布尔化、读时 API 保留新字段、legacy 快照模式保留新字段、内部字段永不投影 | 6/6 OK（含于 jobs 套件 124 项） |
| `tools/test_m2.py` test_10 | 30 字段契约、真实 38 岗位/10 雇主、无禁止字段、无盘符路径/`codex`/`http://` | OK |
| `tools/test_m2.py` test_11/12 | 读时排除非 verified 与过期、49h 后 empty、关闭后撤下与回滚不复活 | OK |
| `tools/test_m2_jobs_js.js` R01/R02/R03/R16 | 真实 payload 形状、桶分布、preferred 不误匹配、未知不满足硬筛选 | 17/17 PASS |
| `tools/test_m2.py` test_05/06/15 | sample 静态数据与嵌入 JSON 一致、live 静态无岗位数据、文案与公开数据边界 | OK |
