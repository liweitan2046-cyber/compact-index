# CompactIndex 招聘供给集中验证报告（RN-SUPPLY-01.1 更新版）

- 更新日期（UTC）：2026-12-18
- 复核范围：美国远程 RN 岗位（Utilization Review / Case Management / Telephone Triage）
- 本轮结论：**PASS**（最终验收条件 11 项全部满足）
- 详细整改过程、反例测试与逐条异常处理见 `QA-01.1.md`；历史首轮报告保存在 `evidence/snapshots/2026-12-17/supply-report.md`

## 一、验收结论

| 验收条件 | 要求 | 实际 | 判定 |
|---|---|---|---|
| 调查雇主 | ≥ 20 | 34 | 通过 |
| 最终有效岗位 | ≥ 15 | 40 | 通过 |
| 有效雇主 | ≥ 5 | 10 | 通过 |
| 最大雇主占比 | ≤ 60% | 45.0%（Centene 18/40） | 通过 |
| 重复岗位 | = 0 | 0 | 通过 |
| 有效岗位申请入口核验通过率 | = 100% | 40/40 = 100% | 通过 |
| 远程及 RN 证据完整率 | = 100% | 40/40 = 100% | 通过 |
| 官方来源可追溯率 | = 100% | 40/40 = 100% | 通过 |
| 字段合规率 | = 100% | 40/40 = 100% | 通过 |
| 人工复核时间 | ≤ 120 分钟 | 实测人工 0.4 分钟（估算 45.4 分钟） | 通过 |
| 新增反例测试 | 全部通过 | 12/12 | 通过 |

本轮未强行保留全部 47 条：6 条进入 `pending-jobs.csv`，1 条官方页 HTTP 404 进入 `rejected-jobs.csv`（`closed_posting`）。所有状态均由 `scripts/qa_rules.py` 基于原始证据独立计算，不采信旧 `verified` 状态。

### 相对首轮的主要变化

- 有效岗位：47 → **40**；有效雇主：14 → **10**；最大雇主占比：42.6% → **45.0%**（仍 ≤60%）。
- 申请入口判定不再以 HTTP 200 直接通过：Workday 托管岗位全部改用官方 CXS 核对 `jobReqId`、标题、`canApply`、`externalUrl`；非 Workday 岗位要求实际表单或可进入的申请流程。
- 新增 `pending-jobs.csv`、`QA-01.1.md`、`test-results.json`；`summary.json` 增加 11 项检查汇总、UTC 日期口径、维护成本实测与历史快照指针。
- 历史快照 `evidence/snapshots/2026-12-17/` 完整保留，未覆盖任何旧证据；本轮快照保存在 `evidence/snapshots/2026-12-18/`。

## 二、采集范围与来源

- 调查 34 家拥有官方招聘入口的雇主；有效岗位来自 10 家：Centene 18、Elevance Health 6、UnitedHealth Group 4、CVS Health 3、Oscar Health 3、Included Health 2、Highmark 1、Magellan Health 1、Point C 1、Imagine360 1。
- 采集渠道：雇主官网 sitemap / 官方职位页、Workday CXS、Greenhouse / Lever 官方招聘板 API、Taleo、iCIMS、UltiPro、Eightfold。Indeed / LinkedIn 等未作为最终来源。
- 本轮实时复核（2026-12-18T00:30:40Z–00:38:53Z）：124 次 HTTP 请求；官方页 44 条 HTTP 200、2 条 SSL 握手超时（Acentra、Newport）、1 条 HTTP 404（UHG 104387978656）；申请入口 45 条 HTTP 200、2 条 HTTP 405（AWS WAF Human Verification）；Workday CXS 31/31 返回 HTTP 200。

### 关键来源发现

1. **Workday 申请页 HTTP 200 不等于有效申请入口**：本轮 Workday 申请页均返回约 15–21 KB 的 SPA 壳页，无表单、无职位内容；有效性全部由官方 CXS `jobPostingInfo`（`jobReqId` + `title` + `canApply=true` + `externalUrl`）确认。
2. **UHG Taleo 申请页**：`jobapply.ftl?job=<req>` 为 Privacy Agreement 表单页；通过 `jobdetail.ftl?job=<req>` 的 `og:title` 与 req 号、官方页 `search-job-apply-url` meta 三方核对职位身份。
3. **Oscar Health**：官方职位页内嵌真实申请入口 `job-boards.greenhouse.io/embed/job_app?for=oscar&token=<id>`，已按实际入口复核并更新 `apply_url`。
4. **Acentra / Newport**：iCIMS 申请页被 AWS WAF 拦截（HTTP 405 Human Verification），官方站 SSL 握手超时，无法静态确认，转 pending。
5. **New York Life**：官方页与 Eightfold API 可确认职位，但申请为页面内 JS SmartApply 组件，静态 HTML 无表单，转 pending。
6. **CorVel**：官方页 200 且含职位标题与 RequisitionNumber，但申请入口跳转通用 UltiPro 登录页，无职位身份，转 pending。
7. **UHG 104387978656**：首轮有效，本轮官方页返回 HTTP 404（页面标题 “Custom Job Error”），按 `closed_posting` 移出有效集。

## 三、有效岗位统计（40 条）

### 3.1 岗位类别与雇主分布

- 岗位类别：Case Management 22、Utilization Review 17、Telephone Triage 1。
- 雇主分布：Centene 18、Elevance 6、UHG 4、CVS 3、Oscar 3、Included Health 2、Highmark 1、Magellan 1、Point C 1、Imagine360 1。

### 3.2 Compact License

- 明确 required：4 条（10.0%）；accepted：25 条；unclear：11 条；not_accepted：0 条。
- 明确要求或接受 Compact 共 29 条（72.5%）；有效岗位中执照条件冲突 0 条（2 条冲突岗位已转 pending）。

### 3.3 发布日期（UTC 自然日口径）

- 统计基准日：2026-12-18（UTC）；定义：`0 <= (as_of_date - posted_date).days < N`。
- 发布日期已知 40 条、未知 0 条、未来日期排除 0 条。
- 近 7 天：13；近 14 天：24；近 30 天：34；超过 30 天：6。

### 3.4 居住州、时区与周末

- 居住限制：未说明 15、要求居住于招聘州 13、限岗位发布地 6、指定州清单 6、限定时区 0。
- 工作时区：明确 24 条 / 未说明 16 条（按有效岗位重算）；周末要求：required 10、explicitly_free 1、unclear 29。
- 公开薪资：32 条（80.0%）。
- 自动化程度：ATS 结构化接口可采集 35 条（87.5%），HTML/内嵌解析 5 条；其中 Workday 托管 29 条。
- 申请入口证据：Workday CXS 确认 29 条；实际申请表单/流程确认 11 条（UHG 4、Oscar 3、Lever 2、Point C 1、Imagine360 1）。

### 3.5 排除与待确认

- 累计排除/失效 801 条：现场或外勤 708、需出差 29、混合办公 18、执照排除 RN 18、已关闭 13（含本轮新增 1 条）、未说明远程 8、非执照岗位 6、RN 非必需 1。
- 待确认 6 条：Centene 1680106、1678861（执照条件冲突）；Acentra 9321、Newport 21486（官方站超时 + WAF 405）；New York Life 44702261（JS SmartApply 无静态表单）；CorVel TELEP012169（通用登录页，无职位身份）。

## 四、数据真实性要求落实

1. 同一雇主同一职位 ID 多州发布只计一个：以 `employer_id + source_job_id`、canonical URL、apply URL 去重，有效岗位重复 0。
2. 排除 Hybrid、纯 LPN、已关闭、已过期及无法核实岗位：分别记入 `rejected-jobs.csv` 或 `pending-jobs.csv`。
3. HTTP 200 或 Apply 按钮不单独证明有效：必须通过 `qa_rules.py` 11 项检查；Workday 申请页 200 壳页不判有效。
4. 不将 Remote 自动推断为全美可申请：`residence_rule` 与 `allowed_residence_states` 按原文记录。
5. 不将 NLC 成员州自动推断为接受 Compact License：仅依据原文 Compact/eNLC/NLC 表述；`compact_license_evidence` 保存原文摘录。
6. 所有执照要求保留原文证据：`license_text`、`rn_license_evidence`、`compact_license_evidence` 均回验原文（47 条全部命中，0 失败）。
7. 未公开字段标记未知：`patient_states` 全部留空；`work_timezone`、`weekend_rule` 未公开者标 not stated/unclear。
8. 原有五条研究样本全部重新核验：Centene 1676761、1678427、1680106、1678861，Point C 5508120008；其中 1680106、1678861 因执照冲突转 pending。
9. 每条记录实际核验时间：`last_verified_at`、`qa_checked_at`、`evidence_checked_at` 均为本轮 UTC 时间。
10. 禁止伪造历史采集记录：2026-12-17 首轮交付与 `live-check` 已原样保存至 `evidence/snapshots/2026-12-17/`，含 SHA-256 清单。

## 五、维护成本实测（P1-02）

| 指标 | 实测值 |
|---|---|
| 自动化执行时间 | 493.3 秒（8.22 分钟） |
| 人工干预时间 | 23 秒（0.4 分钟） |
| 实际人工维护分钟数 | 0.4 分钟 |
| 自动化 + 人工合计 | 8.62 分钟 |
| 成功复核 / 待确认 / 失效 | 40 / 6 / 1 |
| 限流数量 | 0（本轮 124 次请求）；历史首轮快照保留 24 条 429 记录 |
| 每日复核估算（公式） | 45.4 分钟（29×1.0 + 11×0.4 + 40×0.3） |

## 六、后续规则

- 岗位核验满 48 小时自动下架（明确截止时间更早的以提前截止优先）；失效或无法确认的岗位不得推荐。
- 持续供给能力在 M5 开发期间同步监测；付费提醒仍需另行验证持续新增能力，不能仅凭一次库存快照开通。
- 不修改现有 SEO、政策查询、支付和邮件系统；本轮未部署生产、未开通付费提醒。

## 七、限制与未决项

1. Acentra 9321、Newport 21486 受 AWS WAF / 官方站 SSL 超时影响，需人工浏览器复核或等待放行。
2. New York Life 44702261 的 SmartApply 为客户端组件，静态 HTTP 无法确认表单；CorVel TELEP012169 申请需登录且无职位身份，两者保持 pending。
3. Workday 托管岗位依赖 CXS 确认；若 CXS 不可用须转 pending，不得以申请页 200 代替。
4. 发布日期口径仍不完全统一（Workday 取 startDate、Lever 取 createdAt、Greenhouse 取 updated_at 等）；UTC 自然日统计已统一，但字段本身口径差异保留说明。
5. `patient_states` 无岗位公开，全部留空。
6. 本轮 0 次 HTTP 429；429 原始状态保留逻辑由反例测试 T11 与历史快照共同验证。

## 八、交付文件与证据索引

路径根：`D:\codex\compact-index\research\rn-supply\`

| 文件/目录 | 内容 |
|---|---|
| `verified-jobs.csv` | 40 条有效岗位（51 列，含 QA 审计列） |
| `pending-jobs.csv` | 6 条待确认岗位及原因、URL、状态、证据路径 |
| `rejected-jobs.csv` | 801 条排除/失效岗位 |
| `employers.csv` | 34 家雇主（含 pending 岗位列） |
| `summary.json` | 11 项验收条件、统计、UTC 口径、维护成本、检查汇总 |
| `test-results.json` | 12 项反例/对照测试结果 |
| `QA-01.1.md` | 整改报告（P0/P1 逐项说明） |
| `supply-report.md` | 本报告 |
| `evidence/qa-01.1/` | 本轮原始证据（official/、apply/、workday-cxs/、live-check.*、run-meta.json、manual-review.json、run.log） |
| `evidence/snapshots/2026-12-17/` | 首轮交付与 live-check 快照（manifest 哈希） |
| `evidence/snapshots/2026-12-18/` | 本轮交付与 QA 证据快照（manifest 哈希） |
| `scripts/` | `verify_live.py`、`qa_rules.py`、`qa_tests.py`、`build_dataset.py` 等 |

## 九、复现命令

```bash
cd D:\codex\compact-index\research\rn-supply
python scripts/verify_live.py      # 实时复核 47 条，保存原始响应到 evidence/qa-01.1/
python scripts/qa_tests.py         # 反例/对照测试 -> test-results.json
python scripts/build_dataset.py    # 从原始证据重建全部交付文件与 summary.json
```
