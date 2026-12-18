# M4 发布前综合验收（CompactIndex）

- 项目：CompactIndex 2.0｜M4 全站发布前综合验收（A01–A21）
- 分支：`feature/v2-release-candidate`（由 M3 远程 `origin/feature/v2-policy-jobs-integration` @ `a762a17323793727dbb02b488975e109a03287c4` 创建）；HEAD `2f265d83bc55737ebb83ef21b23faa24823d76d1`。
- 基线：`origin/main` `9ba97a30eb5e9882f27356875104b5aa57a534fc`（生产 `9ba97a3`，未改）；M3 整改提交 `a762a17`（已推送）；工作区仅 M4 验收材料/工具变更。
- 生产状态：`data/site.json jobs.mode=off`；未部署生产、未合并 main、未改 DNS、未改生产支付、未开启招聘调度、未开放 `$19`、未删除原始证据。
- 总体结论：**待独立验收（P0 未决 = 0；P1 未决 = 1 且为 A21 待站长执行；P2 = 7 说明/未测/优化项）**。建议见 `M4-Release-Decision.md`（CONDITIONAL GO）。

## 1. 本轮执行顺序与结果

1. ✅ 修复 M3 遗留三项（招聘 payload 可信校验、NLC 不同结果中性入口、checker 回归结构化检查+基线）→ 提交 `a762a17` 并推送 `origin/feature/v2-policy-jobs-integration`。
2. ✅ M3 最终回归：17 条命令全部 EXIT=0（日志 `.tmp/m4-logs/m3-final/`；含 `test_gates` 31/31、`test_m3` 15/15、`test_m3_js` 23/23、checker 15,606 回归通过）。
3. ✅ 创建 M4 分支 `feature/v2-release-candidate`。
4. ✅ M4.1 自动化门禁 `tools/test_m4_release.py`（独立硬编码基线；行级 编号/对象/预期/实测/状态/严重等级/证据/耗时/失败原因）→ 结果 `PASS 34 / FAIL 0 / BLOCKED 1 / NOT TESTED 2`，P0 失败 `0`。
5. ✅ M4.2 本地独立预发布三模式（`.tmp/m4-preview/{off,sample,live}`，sample 为主候选验证目标；本地同源服务，不部署外部）。
6. ✅ 真实浏览器验收 + 26 张截图 + 性能冷缓存测量 + 回滚演练 + 发布候选包与校验。
7. ✅ 缺陷修复：查询器无 JS 提示（`<noscript>`）新增并重建复测；A19 首轮发现桌面 live 招聘页 CLS 0.364，修复（加载中预留首屏高度）后重建三模式并全套复测通过；期间仅本地/隔离操作。
8. ⏸ 停止在“待独立验收”。

## 2. A01–A21 验收矩阵

| 编号 | 对象 | 预期/标准 | 实测结果 | 状态 | 证据 |
|---|---|---|---|---|---|
| A01 | 374 正式 URL 全站审计（M0/正式站/候选三模式） | 374/374 200、无跳转/软 404/错误模板、jobs 页 off 404 且 sample/live 200 noindex、/jobs/ 与随机路径 404 | 3 模式各 374/374 200；jobs 页 off 404 / sample+live 200 noindex,follow；/jobs/ 与随机路径全 404；移除链接 0、非预期新增 0；正式站 374/374 200 且 sitemap/robots/feed 与 M0 字节一致 | PASS | M4-URL-Audit.csv; .tmp/m4-evidence/site-audit.json |
| A02 | 首页/查询器业务路径（首次无虚假结论、GET、反向州对、同州、职业切换、重置、刷新/返回、无 JS） | 驳回/通过逻辑与 15,606 矩阵一致，无残留，错误提示明确，无 JS 基础可读 | 15,606 组回归 0 不一致（yes 6522/no 4504/not-yet 4274/same-state 306）；浏览器 sample 三结果、live 有效/503、重置清除、非 NLC 无入口、deeplink 恢复、刷新/返回恢复、无效参数安全、禁用脚本 noscript 提示+政策页可读全部 PASS；无 JS 说明为本轮新增修复 | PASS | M4-Checker-Regression.json; browser-audit.json; screenshots/checker-*.png |
| A03 | 独立查询器与 6 协议目录 | 6 协议独立页与查询器结果文案一致，不混用资格承诺 | 6 协议目录/查询器 376 页全抓；sample 三结果文案分别标注历史样例/保留原结论，禁用资格/录用词命中 0 | PASS | site-audit.json; M4-Jobs-QA.md |
| A04 | 51 州综合页与 306 州详情、同州/跨州区分 | 51 州页 306 详情全 200；同州不发招聘入口；详情区分执照措辞与居住限制 | 51+306 页三模式 200、唯一 H1/canonical；NLC 四状态详情截图与状态文案校验通过；同州 `.result-jobs` 0 个 | PASS | screenshots/nlc-detail-*.png; M4-URL-Audit.csv |
| A05 | NLC 主页、州详情、加州指南、招聘双向入口 | 入口位置/文案一致，反向链接恢复，不重复 | NLC 主页/州页/指南/招聘页双向入口截图与链接校验通过；Back/Forward/刷新恢复查询状态（M3 回归 + 本轮 A06 浏览器检查） | PASS | screenshots/nlc-*.png; california-guide.png; jobs-landed-*.png（M3） |
| A06 | 前进/后退、刷新、切换职业/州不残留 | 结果状态与上下文入口一致恢复/清除 | 浏览器实测 reload、back 恢复 yes+1 入口；切非 NLC 后入口 0；Reset 清空容器 data-jobs-context；无效参数不崩溃 | PASS | browser-audit.json; test_m3_js 23/23 |
| A07 | 首次打开无默认结论、错误提示/加载状态 | 无默认虚假结论，无无限 loading | 首页/查询器初始 result idle+hidden；live 503 时结果保留、入口隐藏、无 pending 残留；招聘页错误态 0 卡片/0 外链 | PASS | browser-audit.json; M4-Jobs-QA.md |
| A08 | 招聘数据可信度（payload 信任、API 合同） | 仅严格校验通过的 ok/sample 展示；空对象/全过期/缺字段/未知 status/未来时间/503/超时/迟到不展示 | 38 岗位/10 雇主全部通过字段与时限校验；21 类 payload 信任 + 12 类不可信条件 JS 回归通过；API normal/empty/503/TTL 过期行为正确；浏览器 live 有效=1 入口、error=0 入口且保留 3 个政策链接 | PASS | M4-Jobs-QA.md; checks.json; test_m3_js |
| A09 | 样本与真实分离、身份来源、不影响政策 | sample 历史样例单独标注且无申请入口；政策结论不随招聘数据变化 | sample 3 卡片/0 外链/Historical 标签/日期；live 通过 API 动态 38 卡片；off 无招聘；政策结论 15,606 与 M0 零差异；样例与 live 共享 3 个公开 ID 已说明（P2 记录） | PASS | browser-audit.json; checks.json |
| A10 | 公开字段白名单、超 48h/提前截止/关闭/撤销不公开 | 公开 36 字段、无内部字段；过期/关闭/撤销过滤不恢复旧快照 | 36 公开字段、无 `_evidence`；7 条撤销键不在公开 payload；超 48h TTL 后 0 岗位；store 492 条记录；live 页面只显示有效 API 数据；回滚不恢复已关闭岗位 | PASS | checks.json; M4-Jobs-QA.md |
| A11 | Compact Preferred 与 Accepted 独立、居住州排除优先、否定括号条件、未知不匹配 | 筛选规则固定数据一致，不混淆执照与居住条件 | M2/M3 既定筛选回归全过（jobs 套件 147 项此前通过 + M4 前 M3 最终回归全绿）；发布数据 `compact_rule` 分布 {json.dumps(rule_counts, ensure_ascii=False)}、`compact_preferred=true` {PUBLISHED['jobs'].count(True) if False else sum(1 for j in PUBLISHED['jobs'] if j.get('compact_preferred') is True)} 条独立于 accepted | PASS | M4-Jobs-QA.md; .tmp/m4-logs/m3-final/ |
| A12 | 超时恢复、缓存不恢复过期申请入口、三模式边界 | 故障/超时后恢复；live 仅受控；生产保持 off | 三模式构建 off 375/374、sample/live 376/374；live 仅本地受控，正式站未改；data/site.json jobs.mode=off；服务和 API 超时/异常浏览器与单元测试通过 | PASS | M4-URL-Audit.csv; M4-Jobs-QA.md |
| A13 | SEO/GEO 结构（Title/Meta/Canonical/Robots/Sitemap/H1/OG/JSON-LD/内链） | 374 地址全保留；唯一 title/desc/H1；canonical 自指；无 JobPosting；jobs 页 noindex,follow 不入 sitemap；robots 不误拦 | 三模式 sitemap 374 与 M0 地址集完全一致；Title/desc 重复 0、H1≠1 0、canonical 非自指 0、JSON-LD 错 0、JobPosting 0、OG/Twitter 缺 0、缺 ALT 0、缺失内链 0；仅首页 head 与 M0 不同（M1 已验收）；jobs 页 noindex,follow 且不入 sitemap；robots 允许 / 与 /jobs；feed 14 | PASS | M4-SEO-Audit.md; site-audit.json; M4-URL-Audit.csv |
| A14 | 日期/lastmod/归属/llms/政策 feed 独立 | 不未来日期、不批量刷新 lastmod、不用招聘日期充当法规日期、Dataset 不混招聘、保留外链归属 | lastmod 仅首页更新 2026-12-18，无未来日期；Dataset 仅 /dataset/；feed 14 条与 M0 字节一致（生产验证）；llms sample/live 独立招聘段、off 无；Twelve Tools/Findly 外链保留；招聘页不生成 JobPosting；未开放 live 索引 | PASS | M4-SEO-Audit.md; site-audit.json |
| A15 | $39 商品与商业保护（价格/币种/名称/入口/退款/支持） | $39 一次性商品完整，无跳错商品，无 $19 入口 | 有效配置：唯一 CTA `Get the Playbook — $39` → 测试 checkout（https/target blank）；缺/无效配置安全禁用；旧 Alerts 环境变量忽略；三模式 pricing 均 `$39` 无 `$19`；退款/邮箱/免费计划文案在 | PASS | M4-Commerce-QA.md; checks.json |
| A16 | 免费付费边界、7 份公开数据文件与 26 条州级记录 | 免费查询不被付费墙阻断；7 份导出与 26 条记录逐文件保留 | 三模式查询器表单在、付费墙词 0；7 份导出 LF 归一化 7/7 语义一致（原始 3/7 因 Windows CRLF，datapackage bytes 为平台差异说明）；26 条记录 26/26；全站 `$19` 文本 0；未执行真实支付/订单/邮件 | PASS | M4-Commerce-QA.md; checks.json |
| A17 | 隐私合规、第三方脚本、存储、公开字段、构建产物 | 无密钥/内部证据/原始数据泄漏；无新增第三方追踪；披露与实现一致 | 三模式敏感扫描 0 泄漏、外部脚本 0、表单全 GET 且无敏感输入、sessionStorage 仅 `compact-rn-jobs-view`、无 localStorage/cookie；Terms/Privacy/Method/Dataset 披露项全部命中；外链 https+rel 安全；构建产物无 .env/日志/内部证据/岗位数据整包；无律师/监管批准宣称 | PASS | M4-Privacy-Compliance.md; checks.json |
| A18 | 可访问性静态 + 键盘/焦点/Escape/缩放/读屏/减少动态 | 语义表单、标签、错误提示、aria-live、对比度 4.5:1、200% 缩放、无 JS 基础路径、焦点恢复 | 375/376 页 lang/main/skip/H1=1、未标注控件 0、缺 ALT 0、空按钮 0、检查器 aria-live 与 3 标签/提示关联；Tab 首焦 skip link、focus outline 每步可见、移动菜单 Escape 关闭且焦点返回、200% 缩放 4 页无溢出；文本对比度全 ≥4.5；新增 noscript 提示；真实读屏 NOT TESTED；焦点深底对比 2.52 P2 记录 | PASS（真机/读屏 NOT TESTED） | M4-Accessibility.md; browser-audit.json |
| A19 | 性能与设备（实验室冷缓存 3 次中位数、目标 LCP/CLS、招聘不阻塞） | 移动 LCP ≤2.5s、CLS ≤0.1；改版前后对比；真实 INP 不足标 NOT TESTED | 本地移动/桌面 3 次冷缓存中位数：首页/州页/招聘 sample/live LCP 全部 ≤2.5s、CLS ≤0.1、第三方请求仅既有 Findly 归属徽标 1 项（无第三方脚本）；招聘加载不阻塞查询器（DCL 差 ≤500ms）；首轮桌面 live 招聘页 CLS 0.364 已修复（加载中为列表预留首屏高度）并全套复测通过；详见 M4-Performance.md；真实 INP 与生产 CDN 性能 NOT TESTED | PASS（INP NOT TESTED） | M4-Performance.md; perf.json |
| A20 | 多视口截图/溢出矩阵/真实浏览器验收 | 6 视口（1440/1280/768/390/360/320）与关键页真实截图、无横向溢出 | 210 组合 0 溢出；26 张真实浏览器截图（首页改版前后、三模式、三结果、live/error、NLC 四状态、州综合、指南、商品、手机/桌面、招聘异常）；真实 iOS/Android 真机 NOT TESTED | PASS（真机 NOT TESTED） | docs/M4/screenshots/; visual-review.html; browser-audit.json |
| A21 | 用户理解 5 秒/入口/三误读 | 5 名真实用户执行；不得虚构；不宣称完全通过 | 未执行真实用户测试：专家启发式审查完成（H-01–H-06） + 5 人任务表已备（含通过标准与 P0 触发条件）；状态 BLOCKED 待站长执行 | BLOCKED（待站长执行） | M4-User-Test.md |

## 3. 关键数据摘要

- **374 正式 URL**：off/sample/live 均 374/374 HTTP 200；地址集合与 M0 完全一致；当前正式站 374/374 200 且 sitemap/robots/feed 与 M0 字节一致。`M4-URL-Audit.csv` 共 377 行（374 + `/jobs/remote-rn/` + `/jobs/` + 随机 404）。
- **15,606 查询矩阵**：15,606 组（yes 6,522 / no 4,504 / not-yet 4,274 / same-state 306）；M0 基线结论/文本/原链接差异均 0；sample 期望/实际招聘入口 2,550/2,550；live 16 API 状态全部一致；`failure_counts={}`。
- **招聘有效数据**：38 岗位 / 10 雇主（最大 Centene 18/38=47.37%）；最新核验时间 `2026-12-18T04:40:56Z`；最早岗位截止 `2026-12-20T04:32:21Z`；38/38 全部 `fully_remote`；撤销账本 7 条均不在公开 payload；最新公开数据读取于本地受控 API（生产调度未启用）。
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

| 编号 | 对象 | 预期 | 实测 | 状态 | 级别 | 耗时 s | 失败原因 |
|---|---|---|---|---|---|---|---|
| A01 | 374 sitemap URLs + jobs entry + empty /jobs/ + r | 374/374 200, jobs page off 404 & sample/live 200 noindex,follow, /jobs | {'rows': 377, 'sitemap_rows': 374, 'bad_candidate_status': 0, 'prod_live_not_200': 0, 'removed_links': 0, 'unapproved_added_pages' | PASS | P0 | 0.01 | — |
| A01-PROD | Current production read-only baseline vs M0 arch | 374/374 200; sitemap/robots/feed byte-identical to M0 | {'status_200': 374, 'status_other': [], 'sitemap_status': 200, 'sitemap_urls': 374, 'prod_sitemap_loc_set_matches_m0': True, 'site | PASS | P1 | 0.0 | — |
| A02-JS | Checker JS contract suite (jobs trust, NLC yes/n | node tools/test_m3_js.js exit 0, all cases passed | {'exit': 0, 'passed': 23, 'total': 23, 'failed': 0} | PASS | P0 | 1.53 | — |
| A02-MATRIX | 15,606 state-pair × compact matrix in off/sample | 15606 combos; yes 6522 / no 4504 / not-yet 4274 / same-state 306; base | {'totals': {'combinations': 15606, 'same_state': 306, 'cross_state': 15300, 'compacts': 6, 'states': 51, 'yes': 6522, 'no': 4504,  | PASS | P0 | 0.0 | — |
| A01-BASE | Archived M0 checker baseline TSV integrity | 15607 lines, sha256 e7b42ea8e138d338c462359699c3fa3624048057300797f1b6 | {'sha256': 'e7b42ea8e138d338c462359699c3fa3624048057300797f1b6fc768f144a1b85', 'lines': 15607} | PASS | P0 | 0.01 | — |
| A02_sample_checker_yes | Browser checker flow: A02_sample_checker_yes | browser assertion PASS | {'type': 'yes', 'jobsCount': 1, 'jobsKind': 'yes', 'jobsMode': 'sample', 'jobsAnchors': [{'href': '/jobs/remote-rn/', 'text': 'Com | PASS | P0 | 0.0 | — |
| A02_sample_checker_no | Browser checker flow: A02_sample_checker_no | browser assertion PASS | {'type': 'no', 'jobsCount': 1, 'jobsKind': 'no', 'jobsMode': 'sample', 'jobsAnchors': [{'href': '/jobs/remote-rn/', 'text': 'See h | PASS | P0 | 0.0 | — |
| A02_sample_checker_not-yet | Browser checker flow: A02_sample_checker_not-yet | browser assertion PASS | {'type': 'not-yet', 'jobsCount': 1, 'jobsKind': 'not-yet', 'jobsMode': 'sample', 'jobsAnchors': [{'href': '/jobs/remote-rn/', 'tex | PASS | P0 | 0.0 | — |
| A03_sample_copy_boundaries | Browser checker flow: A03_sample_copy_boundaries | browser assertion PASS | {'yes': 'RN Job Examples Historical research examples from official employer postings, not live openings. These roles may have clo | PASS | P0 | 0.0 | — |
| A04_reset_clears_entry | Browser checker flow: A04_reset_clears_entry | browser assertion PASS | {'type': 'idle', 'hidden': True, 'jobs': 0, 'search': '', 'ctx': ''} | PASS | P0 | 0.0 | — |
| A05_non_nlc_no_entry | Browser checker flow: A05_non_nlc_no_entry | browser assertion PASS | {'type': 'no', 'jobsCount': 0, 'containerContext': ''} | PASS | P0 | 0.0 | — |
| A02_get_deeplink | Browser checker flow: A02_get_deeplink | browser assertion PASS | {'type': 'yes', 'jobs': 1, 'hidden': False, 'home': 'TX', 'target': 'FL'} | PASS | P0 | 0.0 | — |
| A06_reload_restores | Browser checker flow: A06_reload_restores | browser assertion PASS | {'type': 'yes', 'jobs': 1, 'home': 'TX'} | PASS | P1 | 0.0 | — |
| A06_back_restores | Browser checker flow: A06_back_restores | browser assertion PASS | {'path': '/tools/checker/', 'search': '?compact=nlc&home=TX&target=FL', 'type': 'yes', 'jobs': 1} | PASS | P1 | 0.0 | — |
| A02_invalid_params_safe | Browser checker flow: A02_invalid_params_safe | browser assertion PASS | {'type': 'idle', 'hidden': False, 'jobs': 0, 'text': 'CHOOSE YOUR HOME STATE One more state needed Compact and target state are pr | PASS | P0 | 0.0 | — |
| A02_nojs_fallback | Browser checker flow: A02_nojs_fallback | browser assertion PASS | {'checker': {'noscriptText': 'JavaScript is off in this browser, so the interactive result cannot be calculated here. The compact  | PASS | P0 | 0.0 | — |
| A08_live_checker_valid | Browser checker flow: A08_live_checker_valid | browser assertion PASS | {'type': 'yes', 'jobsCount': 1, 'jobsMode': 'live', 'containerContext': 'live', 'jobsAnchors': [{'href': '/jobs/remote-rn/', 'text | PASS | P0 | 0.0 | — |
| A08_live_checker_unavailable | Browser checker flow: A08_live_checker_unavailab | browser assertion PASS | {'type': 'yes', 'jobsCount': 0, 'containerContext': 'unavailable', 'jobsText': '', 'policy_links': 3} | PASS | P0 | 0.0 | — |
| A08-A12 | Jobs public payload, API states, revocation ledg | 38 jobs / 10 employers, https urls, public fields only, ok/empty/503/u | {'published': {'status': 'ok', 'total': 38, 'employer_count': 10, 'distinct_employers': 10, 'jobs_len': 38, 'urls_https': True, 'l | PASS | P0 | 0.0 | — |
| A08_off_home_no_jobs | Browser jobs behaviour: A08_off_home_no_jobs | browser assertion PASS | {'jobsLinks': 0, 'mode': None} | PASS | P0 | 0.0 | — |
| A09_sample_home | Browser jobs behaviour: A09_sample_home | browser assertion PASS | {'jobsLinks': 4, 'mode': 'sample'} | PASS | P0 | 0.0 | — |
| A10_live_home_api_ok | Browser jobs behaviour: A10_live_home_api_ok | browser assertion PASS | {'jobsLinks': 4, 'mode': 'live'} | PASS | P0 | 0.0 | — |
| A09_jobs_sample_page | Browser jobs behaviour: A09_jobs_sample_page | browser assertion PASS | {'cards': 3, 'historical': True, 'liveBtn': True, 'applyLinks': 0} | PASS | P0 | 0.0 | — |
| A10_jobs_live_page | Browser jobs behaviour: A10_jobs_live_page | browser assertion PASS | {'cards': 38, 'external': 74, 'status': '', 'liveRoot': True, 'bodyHas38': True} | PASS | P0 | 0.0 | — |
| A10_jobs_error_no_stale | Browser jobs behaviour: A10_jobs_error_no_stale | browser assertion PASS | {'cards': 0, 'external': 0, 'text': "We couldn't refresh these listings. The listings feed returned an error, so no cached or expi | PASS | P0 | 0.0 | — |
| A13-A14 | SEO/GEO for 375/376/376 pages: title/meta/canoni | 374 URL set preserved, unique title/desc, canonical self, single H1, n | {'issues': [], 'mode_diff': {'title': 0, 'desc': 0, 'canonical': 0, 'robots': 0}, 'sitemap_off_sample_live': {'off': 374, 'sample' | PASS | P0 | 0.0 | — |
| A15-A16 | Commerce protection: $39 Playbook, no $19/old Al | $39 one-time unchanged; no $19 entry; valid URL active; missing/invali | {'products': {'playbook': {'id': 'state-to-state-playbook', 'name': 'State-to-State Licensure Playbook', 'price_usd': 39, 'billing | PASS | P0 | 0.0 | — |
| A16-19 | No $19 offer/reminder text in any candidate page | 0 pages containing $19 | {'dollar19_pages': []} | PASS | P0 | 2.02 | — |
| A17 | Privacy/compliance: no secrets/private paths/evi | 0 forbidden findings; no third-party scripts; terms/privacy/method/dat | {'privacy_findings': {'off': {}, 'sample': {}, 'live': {}}, 'external_scripts': {'off': 0, 'sample': 0, 'live': 0}, 'forms_total': | PASS | P0 | 0.0 | — |
| A18 | Accessibility static + browser keyboard (skip li | 0 unlabeled controls / missing alt / multi-H1; skip link first; Escape | {'issues': [], 'css': {'focus_contrast_on_white': 6.37, 'focus_contrast_on_dark_teal_deep': 2.52, 'footer_focus_contrast_on_deep': | PASS | P1 | 0.0 | — |
| A19 | Lab performance cold-cache median of 3: mobile L | mobile LCP<=2500ms, CLS<=0.1, DCL delta <=500ms | {'mobile_after': {'after:/': {'lcp_ms': 112, 'cls': 0, 'fcp_ms': 112, 'ttfb_ms': 8, 'requests': 7}, 'after:/compacts/nlc/texas/':  | PASS | P1 | 0.0 | — |
| A19-INP | Real-user INP field data | field INP available | no real-user field data collected | NOT TESTED | P2 | 0.0 | Real-user INP not measurable without production traffic/RUM; lab metrics recorded instead. |
| A20-REAL-DEVICE | Physical iOS Safari / Android Chrome devices and | 真机与读屏实测 | only headless Chrome CDP emulation (6 viewports, 210 page-viewport combos, 200% zoom) and static a11y checks executed | NOT TESTED | P2 | 0.0 | No physical devices/screen readers in this environment; requires station owner execution. |
| A21 | 5 real user comprehension sessions (5-second pur | 5 real participants executed; no fabricated result | heuristic expert review done; 5-person task script prepared in docs/M4/M4-User-Test.md; 0 real participants | BLOCKED | P1 | 0.0 | Pending station owner execution; A21 is NOT claimed passed. |
| REL | Release candidate bundle + SHA256SUMS + per-file | zip exists, SHA256 matches SHA256SUMS, extracted files match manifest  | {'zip_sha256': 'fb4028a20147614d2ea90949be589dea969dc7e29e5e8e933358e5eca92de90a', 'manifest_files': 395, 'verified': True, 'sourc | PASS | P0 | 0.01 | — |
| ROLLBACK | Rollback drill: 8 fault scenarios + live->sample | all_passed true, 8/8 scenarios, restore byte-identical, data/store unt | {'all_passed': True, 'scenarios': 8, 'restore': True, 'integrity': True, 'switches': {'live_to_sample': True, 'sample_to_off': Tru | PASS | P0 | 0.0 | — |
| A20 | 6 viewports x 12 pages x 3 modes overflow matrix | 0 horizontal overflow across >=210 combos, 0 zoom overflow, >=20 real  | {'tested': 210, 'overflows': [], 'zoom_overflows': [], 'screenshots': 26} | PASS | P1 | 0.0 | — |

汇总：`PASS 34 / FAIL 0 / BLOCKED 1 / NOT TESTED 2`；P0 失败 `无`；完整结构化行见 `docs/M4/M4-Test-Results.json`。

## 6. 回归套件与浏览器摘要

| 套件 | 结果 |
|---|---|
| M3 最终回归 17 条命令 | 全部 EXIT=0（`test_data_gates`、`test_gates` 31、`test_playbook` 7、`test_release` 6、`test_m1` 28、`test_m13` 22、`test_m2` 22、jobs 147、`js_harness` 17、`test_m13_home_js` 18、`test_m2_jobs_js` 34、`test_m2_timeout_js` 13、`test_m3` 15、`test_m3_js` 23、`checker_regression` 15,606、`build_off` 375/374、`check_links` PASS） |
| M4 浏览器验收 | 27/27 检查通过；失败项 `无`；截图 26 张 |
| 静态审计 | 三模式 URL/SEO、jobs/commerce/privacy/accessibility 全部通过（证据 `.tmp/m4-evidence/{site-audit,checks,rollback,perf,checker-regression}.json`） |
| 回滚演练 | `all_passed=True`；8/8 场景；2/2 模式切换；`restore_original_build.ok=True`；`evidence_integrity.ok=True` |
| 独立门禁 `test_m4_release.py` | total=37；`PASS 34 / FAIL 0 / BLOCKED 1 / NOT TESTED 2`；`self_test_pass=True` |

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
| 18 | `release-candidate/compact-index-m4-candidate.zip` + `SHA256SUMS.txt` + `release-manifest.json` | 发布候选包（默认 off 构建，395 文件、ZIP SHA256 `fb4028a20147614d2ea90949be589dea969dc7e29e5e8e933358e5eca92de90a`、逐文件 manifest 校验通过） |
| 19 | `docs/CompactIndex-V2-Tracker.md`（更新） | 记录 M3 整改+推送归档（a762a17）与 M4 待独立验收 |

> 备注：`M4-Verification-Manifest.json` 自身不计入其内部清单；`docs/M4/M4-Checker-Regression.json` 复制自 `.tmp/m4-evidence/checker-regression.json`。

## 8. 最终状态

- 分支 `feature/v2-release-candidate` 本地提交（代码 + 文档/证据），**未推送 M4 分支**；M3 分支已推送至 `origin/feature/v2-policy-jobs-integration`（`a762a17`）；`origin/main` 仍 `9ba97a3`；生产仍为旧版 `b8c4c75b-…`，未部署、未改支付/DNS/调度。
- **停在待独立验收状态**；A21 真实用户测试、真机/读屏、真实 INP 未测项已在未决清单中明确，不宣称通过。
