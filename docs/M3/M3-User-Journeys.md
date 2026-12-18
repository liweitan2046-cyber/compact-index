# M3 用户旅程与真实浏览器证据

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
| 10 | live API 首请求挂起 12s（超时 10s） | 初始 `pending`，9.76s 转为 `unavailable`，无 `.result-jobs`；晚到响应不追加入口 | C10（`after_attr=unavailable`） |
| 11 | API 延迟 4s 返回，期间点击 Reset | Reset 后 `data-jobs-context=""`、`data-result-type=idle`；4.6s 后仍 0 入口、结果仍隐藏 | C11（`pending→""→""`） |
| 12 | 移动端 390×844 | NLC 结果与入口完整可见、无横向溢出 | `checker-mobile.png` |

## 旅程 2｜政策页面 → 远程 RN 招聘（次级上下文入口）

| 来源页 | 实际位置与内容 | 状态/模式证据 |
|---|---|---|
| `/compacts/nlc/` | `.cta-band` 之后新增 `#rn-job-requirements`：`Comparing remote RN roles?` + 雇主可能额外要求/居住与执照分开/Remote≠全美说明 + `Compare example RN job requirements →` + `How job listings are checked`（→ `/method/#jobs-data`） | `nlc-overview.png`、P01/P01b；采样四态截图见下 |
| 其余 5 协议（imlc / psypact / counseling / social-work / pt-compact / telemedicine） | `main` 内 `jobsContexts` 为空、`/jobs/` 链接 0（导航/页脚统一入口除外） | P01c |
| 51 个 `/compacts/nlc/{state}/` | `detail-layout` 之后、`p.detail-context-jobs`：[TX active] `Texas is an active NLC state. That is a license rule, not an employer hiring decision.`；[MA implementing] `Massachusetts has enacted the NLC but is not yet issuing multistate licenses…`；[MI pending] `NLC legislation is pending in Michigan…`；[CA not_member] `California is not an NLC state, so the compact pathway does not apply here…`；均含 `Remote work does not mean a role accepts applicants from every state.` 与 `Checking employer requirements is separate from license status.` | `nlc-state-active.png`、`nlc-state-inactive.png`、`nlc-state-implementing.png`、`nlc-state-pending.png`、P02；51 页静态断言 `test_m3.test_07` |
| `/states/`（州目录） | `main table` 之后 1 个 `[data-jobs-context="states-index"]`：`Nursing roles: compare how remote RN job postings describe license requirements, residency restrictions and schedules. Compare example RN job requirements →` + `Job listings are employment research, separate from compact status data.`；区块内仅 1 个 `/jobs/remote-rn/` 链接 | P03、`test_m3.test_08` |
| `/states/texas/`（51 个州综合页代表） | `.state-summary-grid` 之后 `details.state-jobs-details`，默认折叠，summary `Remote RN roles and Texas compact status`；展开显示护理入口与 `Compare example RN job requirements →` | 桌面 `state-profile.png`、移动 `mobile-state-profile.png`、P04 |
| `/guides/california-rn-endorsement/` | `#scope` 之后、CTA 之前 `#after-california-license` 双栏：左 `After the California RN license: compact rules`（→ `/compacts/nlc/`、`/compacts/nlc/california/`、`/tools/checker/?compact=nlc`）；右 `Comparing remote RN roles?`（→ `/jobs/remote-rn/`，`The $39 Playbook covers license steps, not employer hiring decisions.`）；原指南内容与 `$39` 路径保留 | `california-rn-guide.png`、P05 |

## 旅程 3｜招聘页 → 政策页 → 返回恢复

| 步骤 | 操作 | 实测结果 | 证据 |
|---|---|---|---|
| 1 | `/jobs/remote-rn/`（sample）展开 3 张卡片 | 全部含 `Check NLC rules` → `/compacts/nlc/`、`Open the license checker` → `/tools/checker/?compact=nlc`、`How listings are checked` → `/method/#jobs-data`；Centene NICU 卡片含 `Read Texas licensing rules (license wording)` → `/states/texas/` 与 `Employer license wording names Texas. That license requirement is separate from any residence restriction…`；Magellan 卡片同州居住+执照只保留 1 个 `/states/louisiana/` 链接 | `jobs-to-policy.png`、J02；`test_m3_js` R04–R05 |
| 2 | 勾选 `license=accepted`，排序 `posted`，展开 NICU 卡片并滚动到 Next steps | URL `/jobs/remote-rn/?license=accepted&sort=posted`；2 张卡片（Highmark、Centene）；展开 `rn-detail-centene-1676761`；保存时滚动位置 1557px；sessionStorage `compact-rn-jobs-view` 含 search/scrollY/at/expanded | J03 |
| 3 | 点击 `Read Texas licensing rules (license wording)` | 落点 `/states/texas/`，H1 含 Texas | `jobs-landed-policy.png`、J03a |
| 4 | 浏览器后退 | 回到 `/jobs/remote-rn/?license=accepted&sort=posted`：搜索值空、`license:accepted` 勾选、排序 `posted`、展开卡片仍为 `rn-detail-centene-1676761`、滚动位置 1557px（偏差 0px）；展开卡片内 `/states/texas/` 链接仍在且可见 | `jobs-return-restored.png`、J03b |
| 5 | 过期/失效职位（16s TTL 夹具，live） | 初始 38 条真实岗位与 `View employer posting`/`Open application`；展开首条后约 13.58s 全部自动撤下 → 卡片 0、详情 0、申请入口 0、状态 `No recently verified openings.` | `jobs-expired-removed.png`、J05 |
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
- 数据快照：政策 306 条记录 / 51 州 / 6 协议；招聘 38 条 / 10 雇主（published `2026-12-18T12:00:18Z`）；历史样例 3 条（2026-12-18）。
