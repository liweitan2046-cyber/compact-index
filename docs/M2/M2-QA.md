# M2 QA 与验收证据

- 项目：CompactIndex｜M1 阶段性归档与 M2 招聘页面正式开发（`/jobs/remote-rn/`）
- 分支：`feature/v2-remote-rn-jobs`（基于已验收 M1 提交 `e8dfaf2`；未推送、未合并 main、未部署生产）
- 交付状态：开发、自测、整改、复测、真实浏览器截图与文档完成，**待独立验收**
- 交付目录：`docs/M2/`
- 生产配置：`data/site.json` 的 `jobs.mode` 保持 `off`；未启用生产招聘服务、未启用生产定时、未改正式支付、未开启 `$19` 提醒

## 1. 结论摘要

| 验收组 | 项数 | 自测结果 |
|---|---|---|
| M2-01 ~ M2-25 强制验收条件 | 25 | 25/25 通过（M2-25 生产保持 off，剩余依赖见 §10） |
| P0 招聘请求超时与恢复（T01–T10，含 T07b/T10b/T10c） | 13 | 13/13 通过（Node harness + 真实浏览器 10s 超时实测） |
| M2.1 数据层与公开字段契约 | 30 公开字段 | 通过（6 项契约测试 + 真实 38 岗位/10 雇主） |
| M2.2 页面信息架构与交互 | 全部要求 | 通过（真实 Chrome 桌面/移动操作，见 §5） |
| 12 种特殊状态 | 12 | 12/12 通过（见 §6） |
| 回归测试 | 13 条命令 | 全部退出码 0（见 §8 与 `M2-Test-Results.json`） |
| 新增专项测试 | Python 18 + JS 17 + 超时 13 + 契约 6 | 全部通过 |
| 真实截图 | 23 张 | 全部来自 headless Chrome CDP 实际渲染（`screenshots/`） |

无阻塞缺陷。未实测项已如实标注为 BLOCKED / NOT TESTED。

## 2. 交付文件

| 文件 | 说明 |
|---|---|
| `M2-QA.md` | 本文件：M2-01~M2-25 逐条证据、T01–T10、特殊状态、回归结果 |
| `M2-Design.md` | 信息架构、视觉体系、组件结构、响应式、无障碍与状态设计 |
| `M2-Data-Contract.md` | M2.1 数据层：30 个公开字段、禁止字段、来源与核验规则 |
| `M2-Filter-Matrix.md` | 筛选桶映射、OR/AND 规则、真实 38 条数据的计数与组合结果、未知值处理 |
| `M2-Jobs-Consistency.md` | 同源接口、读时核验、超时、动态撤下、缓存、首页与列表一致性、生产依赖 |
| `M2-SEO-Diff.md` | 新页面 SEO、noindex/canonical、374 sitemap 保护、JSON-LD、_headers、robots |
| `M2-Test-Results.json` | 全部自动测试命令/退出码/耗时、浏览器审计摘要、未测项 |
| `M2-Layout-Metrics.json` | 6 视口布局指标、溢出矩阵、触摸目标、截图元数据 |
| `M2-Verification-Manifest.json` | 关键源码/测试/构建产物/23 张截图的 SHA-256 与版本信息 |
| `screenshots/`（23 张） | 真实 Chrome 截图，覆盖桌面/笔记本/平板/移动/小屏与全部状态 |
| `visual-review.html` | 本地可直接打开的视觉与交互对照页（引用 23 张真实截图） |

## 3. M2-01 ~ M2-25 强制验收条件逐条证据

| 编号 | 验收条件 | 实测证据（自动测试 / 真实浏览器 / 文件） | 状态 |
|---|---|---|---|
| M2-01 | 唯一新路径 `/jobs/remote-rn/`，无 `/jobs/` 空目录页 | 构建 off 375 HTML / 374 URL；sample 与 live 376 HTML / 374 URL；`/jobs/` 下仅 `remote-rn/index.html`；`test_m2.test_01`；off 模式该路径为 404 页（浏览器 `off_jobs_page.title="Page Not Found \| Compact Index"`） | 通过 |
| M2-02 | 首页与独立列表同源 | 首页 `[data-jobs-live]` 与 `/jobs/remote-rn/` 均请求同源 `/api/jobs/remote-rn`，共用 `jobs-validity.js` 核验核心与超时配置；浏览器 `homepage_live_jobs`：首页 3 条 ID 全部属于列表 38 条（`subsetOfLivePage=true`）、`api="/api/jobs/remote-rn"`、`timeout=10000`；`test_m2.test_13`、`test_m2_timeout_js` T08 | 通过 |
| M2-03 | 每个公开岗位有 RN 依据与远程依据 | 30 字段契约含 `rn_evidence_short`、`remote_evidence_short`、`remote_type`；真实 38 条全部非空（`test_m2.test_10`、`test_m2_jobs_js` R01）；详情「Source and verification」展示两条短引（截图 `job-expanded.png`、`license-evidence.png`） | 通过 |
| M2-04 | 关闭/过期/pending/rejected 岗位公开数量为 0 | API 读时仅返回 `verified`：`test_m2.test_11`（49h 后 `empty`、total 0）、`test_m2.test_12`（store 关闭一个岗位后 38→37，回滚后仍 37）；真实浏览器 `official_close_refresh` 38→37 且 `stillPresent=false`；`open_page_expiry` 38→0 | 通过 |
| M2-05 | 申请入口指向已核验官方来源 | 详情「View employer posting / Open employer application page」使用 `canonical_url`/`apply_url`（经主机白名单校验），`target="_blank" rel="noopener noreferrer nofollow"` 且全部 `https`（`expand_collapse.externalRel`、`externalHttps=true`）；不代投、不收简历执照号、不要求注册；`test_m2.test_10/14/15` | 通过 |
| M2-06 | 同字段多选 OR | `test_m2_jobs_js` R08（license required+accepted=25）、R15（每个单选项与暴力过滤一致、组内并集=全集）；真实浏览器组合见 `M2-Filter-Matrix.md` | 通过 |
| M2-07 | 跨字段 AND | R08（accepted∧weekend required=8；accepted∧weekend∧central=2；case_management∧state LA=4）；浏览器 `filter_accepted_and_weekend=8`、`filter_combination=2`、`filter_role_and_state_LA=4` | 通过 |
| M2-08 | 未知条件不得错误匹配硬性筛选 | R04（周末 10/1/27 互斥，`no_weekends` 不混入 `not_stated`）、R05（居住 `not_stated` 不匹配任何州）、R14（经验未知不匹配数值筛选）、R16（合成未知岗位不满足任何硬筛选）；`isUnknown` 覆盖空/not stated/not_stated/unknown/n/a | 通过 |
| M2-09 | Preferred 不得显示/匹配为 Required 或 Accepted | `licenseBucket` 互斥桶：required 4 / accepted 21 / preferred 2 / unclear 11；R02/R03（preferred 岗位不匹配 accepted/required 筛选、标签为「Compact license preferred」不含 required）；真实数据 `JR212506`（unclear+preferred）与 `1676761`（accepted+preferred）均归入 preferred | 通过 |
| M2-10 | 清空恢复 | 浏览器 `filter_remove_chip`（accepted+central → 删 weekend → 2 条）与 `filter_clear_all`（38 条、chips 清空、URL 回 `/jobs/remote-rn/`、徽标隐藏）；`no_results_recovered` 清空后 38 条 | 通过 |
| M2-11 | 返回恢复筛选与滚动、前进后退正常 | `history_before_back/after_back/after_forward`：8→21→8 条，chips 与 `scrollY=380` 均恢复；`view_restore_after_return`（pagehide 后回访 `?license=accepted`，21 条、`scrollY=320`）；`invalid_url_params`（`?license=hacked&state=zz&sort=evil&q=` 忽略无效值，38 条无 chips） | 通过 |
| M2-12 | 详情列表内展开/收起，无独立详情 URL | 浏览器 `expand_collapse`：展开 7 个区块、4 个问题，按钮文案 `View requirements → Hide requirements`，收起后 `aria-expanded=false`；URL 不变；`test_m2.test_14` 无详情路由 | 通过 |
| M2-13 | 问题生成与单击复制 | `test_m2_jobs_js` R13（按实际缺口生成、自然英文、无「I am / my」、完整岗位 0 问）；真实鼠标点击（CDP `Input.dispatchMouseEvent`）后剪贴板读回等于问题原文（`clipboardMatchesQuestion=true`、状态「Copied question to clipboard.」）；剪贴板 API 被拒时回退到已选中只读文本框（`fallbackHidden=false`、`fallbackSelected=true`、Ctrl/Cmd+C 提示）；本地模板无 AI API；`test_m2.test_14` 无 `fetch(`/XMLHttpRequest/openai | 通过 |
| M2-14 | 无 JS 不展示实时承诺/不展示未确认岗位 | live 禁 JS：0 卡、`noscript` 可见（「Live job listings need JavaScript…」）、加载提示被隐藏、无外链岗位（`live_no_js`，截图 `jobs-no-js.png`）；sample 禁 JS：3 条静态示例可读、含核验日期与「Historical research examples, not live openings.」（`sample_no_js`，截图 `sample-no-js.png`）；阻断 `remote-rn.js` 或 `jobs-validity.js` 均 0 卡 fail-safe（`js_blocked_remote_rn`、`js_blocked_core`）；`test_m2.test_05/06/14` | 通过 |
| M2-15 | 请求超时与恢复 | Node：`test_m2_timeout_js` T01–T10（超时 abort、释放 inflight、隐藏旧岗位、下轮恢复、迟到响应不覆盖、正文解析超时、错误类型区分）；真实浏览器：慢服务器首个请求 sleep 13s → 约 10s 后 `state=timeout`、0 卡、文案「The listings feed did not respond in time.」、服务器仅 1 次请求；点击重试 → 38 卡、服务器第 2 次请求（`request_timeout` / `request_timeout_retry`，截图 `request-timeout.png`）；接口 503、离线、恢复均实测（`api_503`、`network_offline`、`network_recovered`） | 通过 |
| M2-16 | 官方关闭岗位下次刷新撤下 | 浏览器 `official_close_refresh`：加载 38 卡后把 `uhg:104451018096` 置 closed，派发 `online` → 37 卡、该岗位不再出现、计数「Showing 37 of 37 verified openings」；`test_m2.test_12`；短间隔刷新夹具（仅测试夹具 `data-jobs-refresh-minutes=0.05`）4.2s 后 API 请求 1→2（`interval_refresh_fixture`） | 通过 |
| M2-17 | 48h 失效/提前截止立即撤下 | 浏览器 `open_page_expiry`：夹具将有效期平移到加载后约 12s，初始 38 卡 → 10.83s 后 0 卡、`state=empty`、文案「No recently verified openings.」、API 仅 1 次请求（截图 `expiry-removed.png`）；读时边界 `test_m2.test_11`；客户端 TTL 边界 `test_m13_home_js` H03/H11、`jobs/tests/js_harness.js` J02/J11/J13 | 通过 |
| M2-18 | 历史回滚不复活已关闭岗位 | `test_m2.test_12`：关闭 → publish（37）→ rollback（目标快照 38，经当前 store 过滤后仍 37）→ 读时仍不含该岗位；与 M1.3 J05 共用 M5.1.1 读时机制 | 通过 |
| M2-19 | 12 种特殊状态完整、英文说明自然、不永久 Loading、不用旧岗位填补 | 见 §6 逐项；失败/空态时 `fetchJobs` 清空 `dataReady/jobs/lastPayload`（`test_m2.test_14` 断言无旧岗位回填逻辑、`test_m2_jobs_js` R16）；状态容器 `role="status" aria-live="polite"` | 通过 |
| M2-20 | 默认 `noindex,follow`、自指 canonical、不进 sitemap、robots 不禁止抓取 | `test_m2.test_02/03/04`：`<meta name="robots" content="noindex,follow">`、`<link rel="canonical" href="https://compactindex.com/jobs/remote-rn/">`、robots.txt 无 `/jobs`、`_headers` 加 `X-Robots-Tag: noindex, follow` 与 `Cache-Control: public, max-age=0, must-revalidate`；sitemap 不含该 URL | 通过 |
| M2-21 | 保留 374 sitemap URL 与全部既有页面 | 三模式构建均 374 URL，集合/顺序/lastmod 不变（`test_m2.test_02`、`test_gates`、`test_m1_homepage`、`M2-SEO-Diff.md`）；off 构建 375 HTML；sample/live 376 HTML 仅多该页 | 通过 |
| M2-22 | 查询器/商品/政策页无回归 | `test_m2.test_17`（`$39` 存在、无 `$19` 独立价格、Twelve Tools/findly、Privacy/Refunds、checker、NLC；checker.json/compacts.json/feed.xml 跨模式字节一致）；`test_gates` CHECKER_MATRIX 15,606 组合不变（no 4504 / not-yet 4274 / same_state 306 / yes 6522）；`checker_regression.js` exit 0；`test_m1_homepage` 28/28；`test_m13` 22/22 | 通过 |
| M2-23 | 桌面与移动真实操作、无溢出、触摸 ≥44px、键盘焦点/Escape | 6 视口（1440×900 / 1280×800 / 768×1024 / 390×844 / 360×800 / 320×700）横向溢出 0（`overflow_any=false`）；移动筛选面板打开/选择/关闭、Escape 关闭且焦点回到筛选按钮、展开卡片无溢出、无遮挡申请入口（`mobile_filter*`、`mobile_escape`、`mobile_expanded`）；触摸目标实测 98 个全部 ≥44px（`below44=[]`）；键盘焦点 `outline: solid 2px`；截图 `desktop-first-screen / laptop / tablet / mobile-first-screen / mobile-full / mobile-small / mobile-filter` | 通过 |
| M2-24 | 公开数据无内部审核/敏感记录 | `public_fields` 30 项白名单重投影；`test_m2.test_10/15` 与 `test_m2_jobs_js` R01 断言 published JSON 与页面无 `verification_method/evidence_path/review_reason/change_history/allowed_hosts/content_hash/notes/operator/raw_text`、无盘符路径、无 `codex`、无 `http://`；无邮箱/密码/文件/电话输入框、无 `action=` 表单；页面无 localStorage | 通过 |
| M2-25 | 不启用生产招聘服务与调度 | `data/site.json` `jobs.mode="off"` 未改（`M2-Verification-Manifest.json` 记录）；off 构建无 jobs 目录、无入口、无脚本、无 API 属性（`test_m2.test_18`、浏览器 `off_mode`：jobsLinks 0、scripts []、api 0）；未改 `.github/workflows`、未改生产支付与 `$19` 提醒；未推送 M2、未合并 main、未部署 | 通过（生产 off） |

## 4. P0 招聘请求超时与恢复（T01–T10）

统一实现位置：`site/static/jobs/jobs-validity.js` 的 `fetchPayload(api, fetchImpl, opts)`，首页 `home-jobs.js` 与独立页 `jobs.js`、`remote-rn.js` 共用；超时值来自 `data/jobs/config.json` 的 `frontend_timeout_ms=10000`（页面属性 `data-jobs-timeout-ms` / `data-jobs-config.timeoutMs`），可用 `COMPACT_JOBS_TIMEOUT_MS` 覆盖。

| 编号 | 验收条件 | 证据 | 状态 |
|---|---|---|---|
| T01 | 正常请求两端渲染有效岗位 | `test_m2_timeout_js` T01（home=1, page=1）；浏览器 live 38 卡 | 通过 |
| T02 | 挂起请求在超时点 abort，两端进入 timeout | T02（homeState=timeout, pageState=timeout, AbortSignal 已触发）；浏览器 `request_timeout` 9.3s 观测 | 通过 |
| T03 | 超时后释放 inflight，下轮刷新重新请求 | T03（requests=2, cards=1）；浏览器重试后服务器请求 1→2 | 通过 |
| T04 | 超时刷新隐藏此前已展示岗位 | T04（before=1 → after=0, state=timeout） | 通过 |
| T05 | 超时后周期刷新可恢复 | T05（requests=4, 两端恢复 1） | 通过 |
| T06 | 网络失败后恢复显示有效岗位 | T06；浏览器离线 0 卡 → `online` 恢复 38 卡（`network_offline`/`network_recovered`） | 通过 |
| T07 / T07b | 迟到旧响应不得覆盖较新结果（首页与列表页） | T07 / T07b（`afterNew=["NEW-2"]`、`afterLate=["NEW-2"]`，请求序号 `requestSeq` 保护） | 通过 |
| T08 | 首页与列表共用核验核心、超时与有效性规则 | T08（coreHasTimeout / homeUsesCore / pageUsesCore / homeAttr / pageCfg 全 true）；`test_m2.test_13` 断言三客户端无裸 `fetch(` | 通过 |
| T09 | 核心缺失或脚本失败时不展示未确认岗位 | T09（homeCards=0, pageCards=0, fetches=0/0）；浏览器 `js_blocked_core` 0 卡、`state=unavailable` | 通过 |
| T10 | 响应正文解析同样受超时保护，错误类型区分 | T10（bodyHang=timeout, hang=timeout, 404=not_found, 500=http, invalid JSON=invalid, network=network, defaultMs=10000）；T10b 超时与 500 状态文案区分；T10c 无 AbortController 环境仍释放并恢复 | 通过 |

额外修复：`jobs-validity.js` 的定时器通过包装函数调用 `root.setTimeout/clearTimeout`，避免浏览器中裸引用触发 "Illegal invocation"；`fetch` 以 `f.call(root, api, init)` 调用。

## 5. 真实浏览器验收摘要

采集脚本：`tools/capture_m2.py`（headless Chrome + CDP，端口 9344；真实鼠标事件 `Input.dispatchMouseEvent`；剪贴板权限经 `Browser.grantPermissions`）。原始记录：`.tmp/m2-browser-audit.json`（本地，不入库）；摘要见 `M2-Test-Results.json`。

| 场景 | 实测结果 | 截图 |
|---|---|---|
| 桌面 live 初始 | 38 卡、`state=ok`、计数「Showing 38 of 38 verified openings」、摘要「38 verified openings from 10 employers · Most recently verified December 18, 2026」、首卡「Discharge Care Management Nurse RN - Remote in TN」 | `desktop-first-screen.png`、`desktop-full.png`、`jobs-live.png` |
| 详情展开 | 7 区块、4 个问题；来源与核验区块含官方链接与两条短引；收起恢复正常 | `job-expanded.png`、`license-evidence.png` |
| 复制问题 | 真实点击后剪贴板读回与问题原文一致；回退路径出现只读文本框并全选 | `employer-question.png` |
| 组合筛选 | accepted=21；+weekend required=8；+central=2；role case_management=21；role+state LA=4；搜索 triage=1 | `filter-combination.png` |
| 空结果与恢复 | 搜索 `zzzz-nope` → 0 卡、标题「No openings match these filters.」；清空恢复 38 卡 | `no-results.png` |
| 排序 | 默认最近核验优先；`?sort=posted` 首卡变为 `R00000071650`（Care Manager, BH - Remote (Louisiana license required)） | — |
| 历史/返回 | back/forward 恢复 8/21/8 条与滚动 380；回访恢复 21 条与滚动 320 | — |
| 移动端 | 390×844：筛选按钮打开面板（`display=block`、`aria-expanded=true`）、选择 Compact required → 4 卡、徽标 1、`Show results` 关闭、Escape 关闭并归还焦点、展开卡片无溢出、98 个触摸目标全部 ≥44px | `mobile-first-screen.png`、`mobile-full.png`、`mobile-filter.png`、`mobile-small.png` |
| 视口矩阵 | 1440/1280/768/390/360/320 及 sample 各视口、home live 移动端：横向溢出全部 false | `laptop.png`、`tablet.png`、`mobile-small.png` |
| 首页入口 | live 首页 3 条岗位（ID ⊂ 列表 38 条）、`data-jobs-timeout-ms=10000`、入口指向 `/jobs/remote-rn/`；阻断 `home-jobs.js` 时 0 行 | `homepage-jobs-entry.png` |
| sample | 3 条研究示例、0 次 API 请求、展开无外链、筛选 unclear=1、摘要标注历史样本与核验日期 | `jobs-sample.png`、`sample-no-js.png` |
| live 禁 JS | 0 卡、`noscript` 可见、无未确认岗位 | `jobs-no-js.png` |
| 空供给/错误/离线 | `empty` 状态标题「No recently verified openings.」；503 标题「We couldn't refresh these listings.」；离线标题「We couldn't reach the listings feed.」；均 0 卡 | `empty-supply.png`、`network-error.png`、`network-error-offline.png` |
| 超时与恢复 | 10s 超时 → 0 卡、`state=timeout`、1 次请求；重试 → 38 卡、2 次请求 | `request-timeout.png` |
| 页面打开期间到期 | 38 → 0 卡，10.83s，`state=empty`，API 1 次 | `expiry-removed.png` |
| 官方关闭刷新 | 关闭 `uhg:104451018096` 后 `online` → 37 卡、该岗位消失 | — |

## 6. 12 种特殊状态

| 状态 | 实现/文案 | 证据 | 状态 |
|---|---|---|---|
| 正常列表 | 38 卡、计数、摘要、chips、排序 | `live_initial` | 通过 |
| 筛选空结果 | `state=no-results`，「No openings match these filters.」+ 清空按钮 | `no_results`，`no-results.png` | 通过 |
| 无有效岗位 | `state=empty`，「No recently verified openings.」 | `empty_supply`，`empty-supply.png` | 通过 |
| 加载中 | `state=loading`，「Checking current listings…」，`aria-live=polite` | `test_m2.test_06`、`remote-rn.js` showState | 通过 |
| 接口不可用（503/degraded/invalid） | `state=unavailable`，按原因显示「We couldn't refresh these listings.」/「The listings feed returned unexpected data.」等 | `api_503`、`js_blocked_core`，`network-error.png` | 通过 |
| 请求超时 | `state=timeout`，「The listings feed did not respond in time.」+ 10 秒说明 + 重试 | `request_timeout`，`request-timeout.png` | 通过 |
| 阅读期间失效（48h/截止） | 到期定时器触发本地核验，0 卡 → `empty` | `open_page_expiry`，`expiry-removed.png` | 通过 |
| 返回后失效 | `pagehide` 后回访重新拉取；`pageshow(persisted)`/`visibilitychange`/`focus`/`online` 重新核验 | `view_restore_after_return`、`test_m13_home_js` H09/H10/H17、`js_harness` J09/J15/J16/J17 | 通过 |
| 无 JS（live） | `noscript` 说明 + 0 卡，无实时承诺 | `live_no_js`，`jobs-no-js.png` | 通过 |
| 未公开执照 | 「Compact wording unclear」+ 详情说明 + 生成执照问题 | 数据 11 条 unclear；`questionsDistribution.license_unclear=11`；`job-expanded.png` | 通过 |
| 未公开薪资 | 「Not publicly stated by the employer.」+ 不估算说明 + 薪资问题 | 6 条未公开；`test_m2_jobs_js` R13；`remote-rn.js` 文案 | 通过 |
| 未公开周末 | 「Not stated」/「Weekends not stated」+ 生成周末问题 | 27 条 `not_stated`；`questionsDistribution.weekend=27` | 通过 |

## 7. 筛选逻辑验证结果

由 `tools/test_m2_jobs_js.js`（真实 `data/jobs/published/remote-rn.json` + `data/compact-states.json`，17/17 通过）与真实浏览器复核：

- 执照互斥桶：required 4 / accepted 21 / preferred 2 / unclear 11（合计 38）；preferred 不匹配 accepted 或 required。
- 周末：required 10 / no_weekends 1 / not_stated 27（合计 38）；`no_weekends` 与 `not_stated` 不混。
- 居住：required_in_state 13 / restricted_states 6 / restricted_to_posting_locations 4 / not_stated 15；`not_stated` 不匹配任何州筛选；地点标签不当作居住要求。
- 时区：not_stated 19 / central 5 / eastern 5 / pacific 4 / multiple 4 / other 1；无 mountain 选项（真实数据为 0，不展示空选项）。
- 角色：case_management 21 / utilization_review 16 / telephone_triage 1。
- 经验：le1 2 / y2_4 30 / y5plus 6；未知不匹配数值筛选。
- 雇主 10 家：Centene Corporation 18、Elevance Health 4、UnitedHealth Group 4、CVS Health 3、Oscar Health 3、Included Health 2、Highmark Health 1、Imagine360 1、Magellan Health 1、Point C 1。
- 组合：accepted∧weekend required=8；accepted∧weekend required∧central=2；required∧weekend required=0；case_management∧state LA=4；state LA=8；state TX=8；state CA=4。
- 搜索：`centene`=18、`triage`=1、`zzzz-nope`=0（标题+雇主名，大小写不敏感，输入截断 80 字符）。
- 选项只展示计数 >0 的值，各组求和=38。
- 详细矩阵与正反例见 `M2-Filter-Matrix.md`。

## 8. 测试结果与退出码

| # | 命令 | 退出码 | 结果 |
|---|---|---|---|
| 1 | `python tools/test_data_gates.py` | 0 | 14/14 OK |
| 2 | `python tools/test_gates.py` | 0 | 31/31 OK；CHECKER_MATRIX total=15606 same_state=306 cross=15300 `{no:4504, not-yet:4274, same_state:306, yes:6522}` |
| 3 | `python tools/test_playbook_gates.py` | 0 | 7/7 OK |
| 4 | `python tools/test_release_gates.py` | 0 | 6/6 OK |
| 5 | `python -B -X utf8 -m unittest tools.test_m1_homepage -v` | 0 | 28/28 OK（导航索引 4 与页脚链接断言已按 M2 入口更新） |
| 6 | `python -B -X utf8 -m unittest tools.test_m13 -v` | 0 | 22/22 OK |
| 7 | `python -B -X utf8 -m unittest tools.test_m2 -v` | 0 | 18/18 OK |
| 8 | `python -B -X utf8 -m unittest discover -s tools/jobs/tests -t .` | 0 | 124/124 OK（含新增 `test_m2_public_fields.py` 6 项） |
| 9 | `node tools/jobs/tests/js_harness.js` | 0 | 17/17 PASS |
| 10 | `node tools/test_m13_home_js.js` | 0 | 18/18 PASS（H01–H18） |
| 11 | `node tools/test_m2_timeout_js.js` | 0 | 13/13 PASS（T01–T10c） |
| 12 | `node tools/test_m2_jobs_js.js` | 0 | 17/17 PASS（R01–R17） |
| 13 | `node tools/checker_regression.js site/static/checker.js .tmp/m2-build/off/assets/data/checker.json .tmp/checker-main-rn.json current` | 0 | pass=true；failure_counts 空 |
| 14 | `tools.check_links.run_audit`（off / sample / live） | 0 | 375 / 376 / 376 页；dead_internal=0、missing_assets=0、invalid_anchors=0、bad_external=0、sitemap_errors=0 |

### 新增专项测试覆盖映射

| 任务要求 | 测试 |
|---|---|
| 真实数据与页面字段一致 | `test_m2.test_10`、`test_m2_jobs_js` R01、`test_m2_public_fields.py` |
| 执照/居住州/时区/周末/经验筛选 | `test_m2_jobs_js` R02–R07、R14–R16；`test_m2` test_14/16；浏览器筛选序列 |
| 多条件、搜索 | R08、R09、R15；`filter_combination`、`filter_role_and_state_LA`、`search_triage` |
| 未知条件不误匹配 | R04/R05/R14/R16；`isUnknown` 断言 |
| 空结果与恢复 | R09、`no_results`/`no_results_recovered` |
| 详情展开与复制问题 | R13、`expand_collapse`、`copy_question`（含回退）、`test_m2.test_14` |
| 筛选恢复、历史恢复 | `history_*`、`view_restore_after_return`、`invalid_url_params`、R11 |
| 请求超时 | `test_m2_timeout_js` T01–T10c、`request_timeout`/`request_timeout_retry`、`test_m2.test_13` |
| 接口故障与恢复 | `api_503`、`network_offline`/`network_recovered`、`js_blocked_*` |
| 岗位撤销、到期 | `test_m2.test_11/12`、`official_close_refresh`、`open_page_expiry`、`interval_refresh_fixture` |
| 首页与列表一致 | `test_m2.test_13`、`homepage_live_jobs`、T08 |
| off / sample / live | `test_m2.test_01/05/06/08/18`、`off_mode`、`sample_*`、`live_no_js` |
| noindex / canonical / sitemap | `test_m2.test_02/03/04` |
| 屏幕尺寸与横向溢出 | `M2-Layout-Metrics.json`（`overflow_any=false`）、`mobile_*`、`keyboard_focus`、`mobile_touch_targets` |
| 不删除或弱化原有测试 | 原 4 套 gates、M1/M1.3、jobs 套件全部复跑通过；`test_m1_homepage` 仅更新 2 处入口路径断言；`test_m2.test_16` 随 CSS 细化加强断言（`max-height: 82vh` 与 sticky actions） |

## 9. 尚未解决问题与限制

| 项 | 状态 | 说明 |
|---|---|---|
| 生产同源读时接口 `/api/jobs/remote-rn` | 依赖未完成（生产保持 off） | 静态托管无法提供读时核验接口；正式接入需 Cloudflare Pages Functions / Workers 挂载 M5.1.1 `public_api.public_response`（M5.2），并完成预发布验证后才可考虑开启 `jobs.mode=live`。本地 `tools/serve_m13.py` 仅用于验证接口契约。 |
| 真实移动设备与屏幕阅读器 | BLOCKED | 仅桌面 headless Chrome 移动视口（dsf=2）与触摸事件模拟；已核对 `role="status"`、`aria-live="polite"`、`aria-expanded`、`aria-controls` 与 DOM 变化，未做真机与读屏器听测。 |
| 跨浏览器（Safari/Firefox）视觉回归 | NOT TESTED | 沿用 M1/M1.3 范围，为 Chrome CDP 实测。 |
| 生产定时与完整招聘更新周期 | 未启用 | M2 未改 `tools/jobs` 采集/核验/发布主逻辑，未启用生产调度；读时核验与本地周期沿用 M5.1.1 已验证机制。 |
| 首页与列表的示例/实时切换 | 按模式构建 | sample/live/off 为构建期模式（`COMPACT_JOBS_MODE` 或 `data/site.json`）；生产默认 `off`。 |

## 10. 复现命令

```bash
# 1) 真实浏览器采集：构建 off/sample/live，运行全部状态与视口场景，生成 23 张截图、审计与指标
python -B -X utf8 tools/capture_m2.py

# 2) 生成 M2-Test-Results.json、M2-Verification-Manifest.json、visual-review.html
python -B -X utf8 tools/build_m2_docs.py

# 3) 本地预览
python -m tools.serve_m13 --dist .tmp/m2-preview/live --data-dir data/jobs --port 8789     # http://127.0.0.1:8789/jobs/remote-rn/
python -m tools.serve_m13 --dist .tmp/m2-preview/sample --data-dir data/jobs --port 8790   # http://127.0.0.1:8790/jobs/remote-rn/
python -m tools.serve_m13 --dist .tmp/m2-preview/off --port 8788                           # /jobs/remote-rn/ 为 404

# 4) 回归命令见 §8
```
