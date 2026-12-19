# CompactIndex 2.0 升级与验收台账

依据 [CompactIndex-Main-Plan.md](CompactIndex-Main-Plan.md) 第 01–11 节。2026-12-17 建账。原方案 SHA256 为 11B3A9D6F587C782FBD3661D7A8232B4896ED99AD76FC6F216E51762E2C10BCF。

当前 **S1 集中式供给验证通过（RN-SUPPLY-01.1），M5.1 招聘数据系统主体开发完成、独立验收结论 PARTIAL；M5.1.1 发布一致性与自动更新专项整改核心发布漏洞已通过独立复验、阶段性归档通过；M1（M1.1/M1.2/M1.3）首页信息架构与视觉重构已通过独立验收并归档推送 origin/feature/v2-homepage（本地与远程 HEAD `e8dfaf2d57758f93d5ed4c7ccc3437dd2ce2fb82`，未合并 main、未部署）；M2 招聘页面（M2.1 数据层 + M2.2 `/jobs/remote-rn/`）开发、自测、整改、真实浏览器验收与文档交付完成；M2.3 招聘筛选准确性与页面体验专项整改（P0-01 执照独立分类、P0-02 居住州结构化解析与排除优先、P1-01 首屏优化、P1-02 岗位比较体验）完成并自测通过，待独立验收（分支 `feature/v2-remote-rn-jobs`，本地阶段性提交，未推送、未合并 main、未部署、生产 `jobs.mode` 仍为 `off`）；M3.1/M3.2 全站业务融合（查询器/NLC/51 州页/加州指南/招聘页双向连接、Method/Terms/Pricing/数据归属/llms.txt/三模式一致性）完成三项独立验收整改并推送 `origin/feature/v2-policy-jobs-integration`（远程 HEAD `a762a17323793727dbb02b488975e109a03287c4`；M3 整改提交 `fix(m3): validate jobs context and strengthen checker regression coverage`；未合并 main、未部署生产，生产 `jobs.mode` 保持 `off`）；M4 发布前综合验收候选分支 `feature/v2-release-candidate`（由 a762a17 创建）完成 A01–A21 自测、真实浏览器/性能/回滚演练与 19 项交付材料，**P0 未决 0，待独立验收**（本地提交，未推送、未合并 main、未部署生产，生产 `jobs.mode=off`，`$19` 未开放，未改支付/DNS/调度）**。主线 1/7 批验收通过，总进度 1/19。未授权生产发布。建账时 main 为 ddcfc3ae60b727e403323e298cfbb9d720efae3d，docs/ 原有 66 个未跟踪文件，另加本台账。以下小项是执行拆分，验收以原方案为准。**2026-12-19 更新**：M4 第一阶段生产发布验收 PASS（`main @ 0520d23` / 生产部署 `77deb5d2-ce39-4a64-8112-49ce7f2bc3ca`，sample 模式）；M5.2 第一单隔离验收 PASS（`feature/v2-m52-live-jobs @ 0e5c988` / 预览部署 `91a7d922-77a0-4946-947f-13ae096670d2`）；M5.2 第二单生产 live 工程就绪（`_routes.json` 三模式、门禁允许 off/sample/live、预览云端真实时钟过期实测与 sample/off 404 隔离实测 PASS，待总指挥独立验收；未合并 main、生产未变）。**A21 真实用户理解测试仍为 0/5 PENDING（未伪造未豁免），真机/读屏器/真实 INP 采样/真实 Creem 交易均 NOT TESTED。**

## 调度顺序

每次只下发当前一项。执行人回报后由验收人核查实际文件、版本、差异和证据，独立复跑适用检查。失败只发修复单，复验通过才改成 [x] 并划线，记录版本、时间和证据。后续变更影响已验项则重开。批次通过不等于阶段放行。

### A 主站融合，当前开发范围

- [x] ~~M0｜冻结旧版、线上差异和可复现基线。~~ 2026-12-17 通过，见 QA-M0。
- [x] ~~S1｜执行集中式招聘供给验证（替代原 7 天供给日志）：至少调查 20 家拥有官方招聘入口的雇主，覆盖 utilization review、case management、triage；按 §05 留存 employers.csv、verified-jobs.csv、rejected-jobs.csv、summary.json、supply-report.md、采集核验脚本与原始证据。结果只决定 B。~~ 2026-12-18 RN-SUPPLY-01.1 整改通过：40 verified / 6 pending / 1 rejected，12/12 反例测试通过，见 research/rn-supply/QA-01.1.md；历史快照 2026-12-17、2026-12-18 保留。
- [ ] M1.1｜导航、页脚、模式开关与窄屏菜单。先验 off，保留 GET、无脚本路径和焦点。A03、A12、A18。 **2026-12-18 独立验收通过并归档推送 origin/feature/v2-homepage（HEAD e8dfaf2，未合并 main、未部署）；开发与自测记录：全站主导航（License Checker / Compacts / States / Updates / Guides / Pricing，非 off 模式插入岗位入口）、五列页脚（保留 Twelve Tools 与 Findly 外链）、`COMPACT_JOBS_MODE` off/sample/live 统一开关（默认 off，非法值回退 off，别名 examples→sample）、≤900px 菜单按钮（aria-expanded / Escape 关闭 / 焦点归还 / 无 JS 链接平铺）；Chrome 实测 390px 打开/关闭/焦点、无 JS 路径、Tab 顺序；docs/M1/M1-QA.md、M1-Design.md、M1-Browser-Audit.json。**
- [ ] M1.2｜按 §04 完成 H1–H7、六职业目录、查询、政策、指南、FAQ 和原商品。off 隐藏岗位，先验非岗位部分。A02–06、A12、A14、A16、A18。 **2026-12-18 独立验收通过（50/50、18/18、17/17、39 哈希、374 sitemap、0px 选择框、593/616px 按钮、320 无溢出、off/无 JS 降级、5 分钟刷新撤下均通过）并归档推送 origin/feature/v2-homepage；开发与自测记录：首页 H1–H7 重构（唯一 H1、首屏查询卡片 1440×900 内完整可见、六行职业目录实时计数、51 州与 6 协议探索、政策更新含 Upcoming 分组、指南/方法/Playbook $39 保留、5 条 FAQ 与 JSON-LD 逐条一致、独立声明）、招聘 H4 四态（off 隐藏无空白 / sample 3 条带日期样例 / live 本地发布数据过滤后 3 条 / error 与 empty 降级）、查询器 GET 与判定逻辑不变（checker.js 与 checker.json 字节一致，15,606 组合回归通过）；五视口 × 10 页横向溢出 0；375 HTML / 374 URL 不变，仅首页 Title/Description/H1 与 sitemap 首页 lastmod 更新；新增 28 项 M1 测试，Python 204 + JS 17 全通过；15 张真实截图 + visual-review.html。未推送、未合并 main、未部署生产。**
- [ ] M2.1｜独立数据、内部日志、来源许可与校验器。人工复核样例和反例，禁止内部数据进公开包。A08、A09、A11、A15。 **2026-12-18 开发与自测完成、待独立验收：复用 M5.1/M5.1.1 数据系统（无第二套采集），`public_fields` 扩展为 30 项（新增 location_label、remote_evidence_short、rn_evidence_short、patient_states、compact_conflict 布尔化），`compact_preferred` 与 `compact_conflict` 独立于 required/accepted，内部 `conflict` 原文、verification_method、evidence_path、review_reason 等 25 项禁止字段永不公开；真实 published 38 岗位/10 雇主；新增 `tools/jobs/tests/test_m2_public_fields.py` 6 项、`tools/test_m2_jobs_js.js` 17 项（真实数据与桶分布、未知不误匹配、Preferred≠Required）、`tools/test_m2.py` 18 项；招聘套件 124 项通过；详见 docs/M2/M2-Data-Contract.md、M2-Filter-Matrix.md。**
- [ ] M2.2｜唯一新增 /jobs/remote-rn/、首页同源两条对照、筛选与返回恢复、异常降级和搜索开关。A02、A08–13、A17。无有效样例仅交查询版，不勾掉缺失的融合工作。 **2026-12-18 开发与自测完成、待独立验收：唯一新路径 `/jobs/remote-rn/`（off 不产出、sample/live 构建 376 HTML 且 sitemap 仍 374；noindex,follow + 自指 canonical + CollectionPage/BreadcrumbList、无 JobPosting）；首屏真实 38 岗位/10 雇主摘要与覆盖说明；筛选第一行 License requirements/Work timezone/Weekend schedule + More filters（Role/Experience/Residence/Specialty/Employer，仅展示有数据项），同字段 OR、跨字段 AND、未知不误匹配、Preferred 独立桶；搜索、URL 状态、返回/历史恢复与无效参数忽略；列表内展开 7 区块与按缺口生成问题（真实鼠标点击复制 + 剪贴板不可用回退）；12 种特殊状态；P0 超时修复（共享核心 AbortController 10s、正文解析保护、释放 inflight、迟到不覆盖、失败清空旧岗位、Retry/online 恢复）T01–T10c 13/13；真实 Chrome 6 视口横向溢出 0、触摸 98 项全部 ≥44px、Escape/焦点/移动筛选面板通过；23 张真实截图 + `docs/M2/`（M2-QA.md 逐条 M2-01~M2-25、M2-Design.md、M2-Data-Contract.md、M2-Filter-Matrix.md、M2-Jobs-Consistency.md、M2-SEO-Diff.md、M2-Test-Results.json、M2-Verification-Manifest.json、M2-Layout-Metrics.json、visual-review.html）；全部回归退出码 0；未推送 M2、未合并 main、未部署、生产 `jobs.mode=off`。**
- [ ] M3.1｜Checker、NLC、州页和加州指南双向连接，逐条走通 §03 四条路径。A03–07、A10、A12。 **2026-12-18 开发与自测完成、待独立验收：查询器 NLC 跨州有效结果后上下文入口（sample 历史样例带核验日期 / live 仅可信数据可用时展示；未开始、同州、非 NLC、仅一州、无效参数、失败、超时、重置、切换职业/州均不展示不残留；GET/刷新/前进后退恢复；Reset 按钮）；`/compacts/nlc/` CTA 后入口、其余 5 协议无入口；51 个 NLC 州详情按 active/implementing/pending_legislation/not_member 状态文案、位于官方证据与下一步之后；`/states/` 单一护理行与 51 个州综合页折叠详情入口；加州 RN 指南保留原路径与 `$39` 并加入 NLC/查询器/招聘/对比双栏；`/jobs/remote-rn/` 详情反向链接 NLC 政策/查询器/方法/州规则（执照措辞与居住分开，同州不重复链接），返回恢复 URL/筛选/排序/滚动/展开，过期职位自动撤下且不恢复过期内容或申请入口；真实 Chrome 51/51 检查、21 张截图、6 视口 × 12 页 72 格溢出 0；新增 `tools/test_m3.py` 15 项、`tools/test_m3_js.js` 19 项通过；全部回归 EXIT=0；docs/M3/ 交付；未推送、未合并 main、未部署、生产 `jobs.mode=off`。**
- [ ] M3.2｜核对 Method、Terms、Pricing、数据归属、结构化数据、llms.txt、日期、feed、隐私和 $39。A13–17。 **2026-12-18 开发与自测完成、待独立验收：Method `#jobs-data` 8 项边界、Dataset 说明与 Dataset JSON-LD 保持政策数据、招聘不入计数/Atom/数据集；Terms 增独立研究与申请跳转声明、Privacy 披露 URL/搜索/sessionStorage `compact-rn-jobs-view`/同源 `/api/jobs/remote-rn`/Cloudflare/外部跳转，不声称未收集任何数据；Pricing `$39` 保持、`$19` 不开放不展示、三模式政策与价格主内容一致；对比基线 `6fba9da`：三模式 HTML 375/376/376、sitemap 374 字节一致、feed 14 字节一致、Title/Description/Canonical/Robots/JSON-LD 变更 0，招聘页 `noindex,follow` 不入 sitemap、全站无 JobPosting，llms.txt 仅在 sample/live 追加独立招聘段；三模式模式来源统一（off 无招聘配置/资源/链接）；新增 M3 测试与全量回归通过；详见 docs/M3/M3-QA.md、M3-SEO-Diff.md、M3-Test-Results.json。**
- [ ] M4.1｜按 §08 改造门禁、链接检查、CI、README，纳入反例及浏览器测试。独立预期集合，禁止降低旧断言。A01–18 全量复跑。
- [ ] M4.2｜预发布实测四条路径、四尺寸截图、键盘、真机、性能、5 人测试和回滚演练。复核 A01–21 与 §11 三个站长判断，给出 A 结论。
- [ ] A 发布｜站长明确授权后执行 §10。保存恢复点，15 分钟内冒烟，随后限速检查旧 374 URL，24/72 小时监控，第 7/14/28 天复盘。观察项不阻塞首发。

### B 在招，独立决策

- [ ] S7｜验收当日复核 B01：有效岗位 ≥15、有效雇主 ≥5、单家占比 ≤60%，且其余硬性指标全部满足为 PASS，立即进入 M5；有效岗位 8–14 或其他硬性指标未全部满足为 PARTIAL，继续扩大来源当天重验；完成至少 20 家调查后有效岗位不足 8 条为 FAIL。**2026-12-18：M5.1 按更严规则实测 38 有效岗位 / 10 有效雇主 / 最大雇主占比 47.4%（centene 18/38），独立快照见 research/rn-supply/evidence/snapshots/2026-12-18-m51/，待独立验收复核。**
- [ ] M5.1｜供给达标后做同域接口、人工审核、提前截止或 48 小时撤下、5 分钟刷新、三种空态与异常恢复。B02–05。**2026-12-18 开发与自测完成（docs/jobs/M5.1-QA.md、M5.1-Architecture.md、M5.1-Operations.md、M5.1-Test-Results.json（74 Python + 10 JS）、M5.1-Data-Quality.md、M5.1-Cost.md、M5.1-Verification-Manifest.json）；独立验收结论 PARTIAL：38 有效岗位/10 雇主/47.37%、证据存在、74/74 Python、10/10 JS、74 哈希一致、执照分类已修正等通过；发现 P0-01 关闭后公开数据未即时撤下、P0-02 历史回滚复活已关闭岗位、P0-03 定时运行顺序不可靠，以及 P1-01 缓存一致性、P1-02 人工维护成本、P1-03 测试覆盖待补，转 M5.1.1 专项整改。本地实现，未部署、未 push、未启用生产定时。**
- [ ] M5.1.1｜发布一致性与自动更新专项整改（仅整改，不重做 M5.1）：P0-01 状态撤销/人工关闭即时撤下与读时联合校验、P0-02 安全回滚服从最新可信状态、P0-03 统一 `run_cycle` 顺序执行 + 运行锁 + 失败隔离、P1-01 缓存不超过剩余有效期与过期保护、P1-02 pending 分类与 20 条样本复核（真人耗时未实测）、P1-03 新增 ≥20 项自动化测试。**2026-12-18 整改完成、待独立验收：docs/jobs/M5.1.1-QA.md、M5.1.1-Publish-Consistency.md、M5.1.1-Operations.md、M5.1.1-Maintenance.md、M5.1.1-Test-Results.json（118 Python = M5.1 回归 74 + 新增 44；17 JS）、M5.1.1-Verification-Manifest.json；真实公开数据 38 岗位/10 雇主；真实周期日志 data/jobs/logs/cycle-m511-cycle-01.json（status=ok）；原站四套回归 14/31/7/6 通过、build 375 页/374 URL、check_links PASS；未部署、未 push、未启用生产定时。** 2026-12-18 独立复验与阶段性归档：核心发布漏洞（P0-01/P0-02/P0-03、P1-01/P1-03）已通过独立复验，GitHub 开发分支推送成功（本地与远程 HEAD 均为 a072222），Python 118/118、JS 17/17、Windows 运行锁修复、本地备份 1762 文件 SHA256 校验全部通过，阶段性归档正式通过；剩余问题（Windows 运行锁修复细节与完整招聘更新周期运行证据）随 M1 处理，见 docs/M1/M511-Final-Fixes.md（真实周期 m1-fullcycle-01：status=ok、659.55s、141 请求、核验 47→38 verified、发布 38 条/10 雇主、quality critical 0）。**
- [ ] M5.2｜复核 B01–06、A 回归、函数部署与降级，单独授权后开 live。连续 48 小时无可确认供给暂停新增付费并退回样例入口。
- [ ] M5.3｜B07 连续两周供给及撤下、内容和渲染达标后另判索引，否则保持 noindex。按 §07 核对 sitemap 和搜索表现。

### C 付费，独立决策

- [ ] M6.1｜稳定类别、审批、样信与连续 10 个工作日内部模拟。近两周每周每个开放条件组 ≥3 条不同有效匹配。C01。
- [ ] M6.2｜独立 SKU、服务条款、偏好、订单六路径、投递、退订、退款、数据删除及停服演练。C02–06。
- [ ] M6.3｜复验 C01–06 和旧站，生产收款与发送分别获批后方可试售。按 §06、10 记录实际成本与交付。

### D 有条件扩张

- [ ] D1｜按 §07、10 评估四周独立需求与来源、300 次合格访问及首购、至少两个完整到期批次、真实复购和净贡献。证据不足维持单页，不自动扩张。

## S1 执行单

> 2026-12-17 变更：取消连续 7 天供给日志的前置要求，S1 改为一次性集中式招聘供给验证，验收口径见《主方案》第 05 节与 B01。以下原 Day 1–7 条目仅作留存参考，执行以集中式验证的交付文件（employers.csv、verified-jobs.csv、rejected-jobs.csv、summary.json、supply-report.md）为准。

原 Day 1 记录要求（已由集中式验证替代）：证据存于 .tmp/v2/S1/，不进公开目录。保留原有工作，禁止部署、发信、提交申请或更改支付。以 §05、11 为准。

1. employers.csv 列出 20 家不同候选雇主、稳定 ID、官方招聘入口、指定 ATS 租户及授权来源、访问许可核查结果、目标类别。覆盖 utilization review、case management、triage。访问许可不明确不自动采集。
2. 真实轮查，记录起止时间、时区和实际分钟，每天合计最多 120 分钟。scans.csv 每家逐日记录检索范围、原始数、异常及零结果。未查与零结果分开。分配后续 6 天复查时间，不补造记录。
3. jobs.csv 按 §05 数据合同记录候选与证据。以雇主 ID 加职位 ID 去重，合并多地。保留内部核验历史 reviews.csv。仅明确 fully remote 且接受 RN、身份与正文一致、未关闭未到期、可达申请入口并经人工核实的岗位计入已核实。遇 403、超时或身份变化先待核。样例不得直接计入。不根据地点推断执照或居住限制。
4. daily.csv 汇总扫描雇主数、原始数、去重数、重复数、新增核实、当日有效、关闭、待核、有效雇主数、最大单家占比、时区及限制、复查与总分钟、来源索引。零库存时占比标不适用。按更早的明确截止和核验后 48 小时计算有效性。
5. S1-report.md 按 §11 报告路径、工作版本、首日实际结果、缺口和 Day 2–7 计划。沿用 M0 证据引用未变化的基线。S1 验启动与首日真实性，S7 单独验 B01，不能提前判定供给通过。回报后等 M1.1 指令，继续逐日记录。

M1.1 开始前保留 v2-m0-baseline 不动，先核对远端最新 main，在独立开发分支纳入生产变更并复测。不得直接基于过期的本机 origin/main 开发。

## M0 执行单

在仓库根目录执行。只做取证，不改生产、业务代码、原商品、测试和源数据。保留 docs/ 和既有改动。不要清理、推送、触发工作流或部署。

1. 先保存原分支、完整 HEAD、工作区及暂存差异、所有未跟踪文件清单。使用独立本地分支或工作副本，记录实际路径。若 HEAD 已变，先保留两版差异，不覆盖任何已有工作。记录环境、依赖、时区、时间和部署方式。只记录配置键名。生产部署 ID 无权读取时标“未取得”，不得拿 Git ID 代替。
2. 重建前先保留现有构建包、sitemap、导出、授权包和 Playbook 的副本或可还原快照及 SHA256。证据建议放在仓库根 .tmp/v2/M0/，禁止放入公开目录或提交敏感材料。保留重建步骤。
3. 保存线上及本地 sitemap 原件，双向比较集合。按旧 374 URL 限速 GET，记录原状态、最终地址、跳转、canonical、标题、软 404 和异常。再测随机不存在路径、robots 和政策 feed。关键页保存标题、描述、H1、官方引用、日期、价格和购买去向，覆盖首页、Checker、NLC、州详情、非护理、加州指南、定价、条款、方法和数据页。分开记录线上、旧本地和重建版差异。不要下单。按 A20 保存改版前同环境三次冷缓存原始值与中位数，无法实测注明缺口。
4. 核实依赖和证据归档后在独立环境按以下原命令逐条执行，保存每条日志及退出码，任一非零停止本批并报告。先确保 .tmp 存在。完整归档可用时追加 python tools/verify_quotes.py，缺失时说明。

```powershell
python site/build.py
python tools/build_release_bundle.py
python tools/build_playbook_product.py
python tools/test_data_gates.py --ci
python tools/test_gates.py
python tools/test_release_gates.py
python tools/test_playbook_gates.py
python tools/check_links.py
node tools/checker_regression.js site/static/checker.js site/dist/assets/data/checker.json .tmp/checker-main-rn.json current
```

5. 固定 checker.js、checker.json 及哈希。除原报告外，用独立临时采集脚本留存每个 compact/home/target 的结果类型、官方主链接和限制语，保留脚本和复现命令，不修改原测试。核对 15,606 组，同州 306，跨州 15,300，yes 6,522、no 4,504、not-yet 4,274，重复 0。另存 CA 双路径、TX 方向、社工状态证据。核对 375 HTML 含 404、374 sitemap、6×51、26 州记录、7 公开文件与 $39 商品。差异逐条解释，不改预期凑数。
6. 在证据目录交付 M0-report.md，按 §11 附环境、提交、模式、变更表、证据索引、复现方法、失败和未取得项、恢复目标。附下表副本，记录基线实测，不能提前宣布新版通过。回报实际绝对路径和阻塞。停止，等待验收。

M0 通过依据为 §08 可复现、差异可追溯、缺口如实标识。未取得的发布恢复点必须在发布前补齐。M0 不替代 A01–21。

## 原方案逐项验收记录

每次以当前候选版本为准。状态仅用通过、失败、未验、本阶段不适用。每行证据编号关联环境、时间、提交、实际结果、阻塞和下一动作。P0 失败或未验禁止对应阶段放行。P1 修复或记录影响、负责人、日期并由站长裁决，例外不标通过。不得用模拟器冒充真机或用模拟数据冒充真实供给。

| 编号 | 级别 | 操作 | 原通过标准和证据 | 状态 | 证据与结论 |
|---|---|---|---|---|---|
| A01 | P0 | 对比发版前后路径集合 | 原 374 个正式地址逐条 GET 返回 200，无意外跳转、软 404 或 canonical 改向。仅增加 RN 一个正式路径。随机不存在路径返回 404；提交差异表 | 未验 | — |
| A02 | P0 | 1440×900、1280×720、390×844、360×800 首次进入首页 | 桌面无需滚动可见表单提交和 RN 入口。手机首屏看见 RN 入口和表单起点。两类人无需先做另一项任务。各留一张内部验收截图 | 未验 | — |
| A03 | P0 | 首次打开、清空、缺字段提交、重复提交 | 无默认州和伪造结果，错误明确定位到缺项；完整提交后只有一份结果及一组官方入口，不重复附加岗位 | 未验 | — |
| A04 | P0 | 分别打开 /tools/checker/?compact=nlc&target=CA 和 /tools/checker/?compact=nlc&home=TX&target=CA | 前者持照州为空且不自动判断，后者自动执行并与旧版一致。非法代码不替换成默认州 | 未验 | — |
| A05 | P0 | 测试 NLC TX→FL、TX→CA、TX→TX、反向州对，切换至其他五项协议再返回 | 同州与跨州原有分支、办理入口及顺序保持。仅 NLC 跨州完整结果附加 RN 入口，同州只保留原提示。重选后无残留 | 未验 | — |
| A06 | P0 | 运行完整矩阵并逐项比对结果类型、官方主链接和限制语 | 固定数据 15,606 组，无差异、重复或错配。总数对上仍需独立校验 CA 路径、TX 方向、社工状态。提交报告和逐项差异 | 未验 | — |
| A07 | P0 | 爬取 6 个协议、306 个详情、51 个州、指南和查询器 | NLC 主文入口出现在证据之后。其余 255 个非 NLC 详情无岗位正文推荐；州总页仅护理区域可进入。排除公共头尾再统计 | 未验 | — |
| A08 | P0 | 在首页与对比页核对每条样例 | 每条有雇主、职位标识、证据、日期、关键限制与状态。样例日期清楚，零个在招承诺。首屏统计不混用两类核验日期 | 未验 | — |
| A09 | P0 | 用未写周末、仅地点标签、明确接受、要求多州、资格冲突五种固定样本筛选 | 未写周末不命中免周末。地点标签不命中居住州。冲突不命中明确接受或要求。未知值保留且清楚可见 | 未验 | — |
| A10 | P0 | 叠加筛选、无结果、清空、打开雇主再返回 | 结果数与可见条数相符，筛选互不覆盖，空态能一步清空，返回不丢条件。出站无邮箱、持照或住址参数 | 未验 | — |
| A11 | P0 | 注入同一职位多州副本、错误域名、其他租户、非 HTTPS、缺失证据和异常标记字符 | 重复不计数；错误来源及无证据记录不得发布。内容按文本转义。不得为通过测试放开全站雇主域 | 未验 | — |
| A12 | P0 | 关闭 JS、阻断 checker.json、使岗位脚本加载失败分别测试 | 协议、州、官方来源和历史示例可直接读。查询不可用时明确给出手工查找路径，无永久加载或假成功。岗位异常不影响查询 | 未验 | — |
| A13 | P0 | 分别构建 off、examples、允许索引的 live 测试版本 | 精确命中第 07 节三组数量和 URL 集合。唯一 title、description、H1，合法 JSON-LD，无错误 JobPosting、误封旧页或参数污染 | 未验 | — |
| A14 | P0 | 比对日期和归属 | 仅实质变更页修改 lastmod，不晚于真实编辑日期。虚构未来日期、给全站统一改日期的反例必须失败。政策 Atom 不含岗位 | 未验 | — |
| A15 | P0 | 核对所有导出及付费包 | 7 份公开数据文件、授权范围、26 条州记录与既有清单一致。逐文件比内容并解释构建时间等非业务差异。职位数据、邮箱均为零 | 未验 | — |
| A16 | P0 | 测试 $39 有效配置、缺配置、无效配置及旧 Alerts 有值四种情况 | 有效时只去原正确商品；无效或缺失安全回退。标价、领取范围与条款一致。没有 $19 结账、政策提醒误售或自动续费 | 未验 | — |
| A17 | P0 | 对首页、RN、Checker、定价页记录网络请求与浏览器存储 | 保留原披露范围，首发不加追踪脚本或用户库。未同意不采集邮箱，无私密资料或凭据出现在 HTML、导出和请求参数 | 未验 | — |
| A18 | P0 | 320–1440px、200% 缩放、手机横竖屏、纯键盘完成四条路径 | 无全页横向滚动、遮挡、失焦和键盘陷阱。控件有标签，焦点清晰，结果可播报，错误及状态不只依赖颜色 | 未验 | — |
| A19 | P1 | Chrome、Safari、Firefox 及 iOS Safari、Android Chrome 核对重点路径 | 触控区目标 44×44 CSS px，正文对比度至少 4.5:1。长雇主名与复杂经验要求不截断。模拟器和真机结果分列 | 未验 | — |
| A20 | P1 | 同设备、同网络、清缓存各测首页和查询器三次取中位数 | 移动实验室 LCP 目标 ≤2.5 秒，CLS ≤0.1，记录相比基线变化。岗位不阻塞表单。线上有足够样本再核对 p75 INP ≤200ms，数据不足标未验 | 未验 | — |
| A21 | P1 | 让 5 名目标读者看首页 5 秒，再执行找规则与看岗位两个任务 | 至少 4 人能说出两个用途，并在 10 秒内各自找到入口。若误以为个人已获许可或示例必然在招，按 P0 纠正文案 | 未验 | — |
| B01 | P0 | 检查集中式招聘供给验证数据集与当天复核快照 | 满足第 05 节最低通过线（雇主 ≥20、有效岗位 ≥15、有效雇主 ≥5、单家 ≤60%、远程且接受 RN 100%、官方来源可追溯 100%、有效申请入口 100%、重复 0、字段规范 100%、每日复核预计 ≤120 分钟），实际工时可承担。逐条追溯至唯一来源，不能用示例或重复地点凑数 | M5.1 实测达标（38/10/47.4%），待独立验收 | research/rn-supply/evidence/snapshots/2026-12-18-m51/ |
| B02 | P0 | 用固定时钟模拟核验后 47:59:59、48:00:00，另设提前截止时间 | 前一刻可见，到期即从接口、首页、列表和待发队列移除，早截止优先，UTC 与本地日期转换测试通过 | M5.1 已实现并自测（B01–B10）；M5.1.1 增加剩余 1s/10s/29s/到期缓存边界与关闭即时撤下，待独立验收 | docs/jobs/M5.1-QA.md；docs/jobs/M5.1.1-QA.md |
| B03 | P0 | 模拟 200 已关、404、跳回招聘首页、403、超时和职位 ID 变化 | 均不向用户推荐。关闭与待确认分别记录，恢复需重新核验。历史重复不冒充新职位 | M5.1 已实现并自测；M5.1.1 增加关闭即时撤下、硬规则不可绕过与重新核验恢复，待独立验收 | docs/jobs/M5.1-QA.md；docs/jobs/M5.1.1-QA.md |
| B04 | P0 | 停止采集与重新构建，模拟 API 失败、缓存恢复、长时间打开和切回前台 | 到期仍自动撤下，故障不显示过时列表。接口不暴露内部备注。筛选空、库存空、接口错误三种界面分别验证 | M5.1 已实现并自测；M5.1.1 增加构建失败/store 损坏/账本损坏 fail-safe、CDN 旧数据降级与 focus/history 复核，待独立验收 | docs/jobs/M5.1-QA.md；docs/jobs/M5.1.1-QA.md |
| B05 | P0 | 从两个入口核对同一职位，复核当日可见全量来源 | 职位 ID、限制、有效时间和用词一致。原始申请入口可达，无代填。政策结论不随供给变化 | M5.1 部分自测（公开接口/本地页面同源），正式页面与生产入口待 M5.2 | docs/jobs/M5.1-QA.md |
| B06 | P0 | 预发布环境实际访问函数、静态路径和错误路径 | 接口返回预期 JSON 与缓存头，旧静态路由、404、Checker 和 $39 流程正常。无意外全站函数拦截 | 本阶段不适用 | — |
| B07 | P1 | 第二周评估搜索开放条件 | 达标后才切换索引并检查 sitemap、渲染正文与 Search Console。未达标继续 noindex，记录缺口 | 本阶段不适用 | — |
| C01 | P0 | 审阅审批、样信、条件组和模拟记录 | 商品获支持、10 个工作日模拟通过、覆盖可解释。无依据的交付能力不售卖 | 本阶段不适用 | — |
| C02 | P0 | 比对首页、岗位、FAQ、定价、条款、结账、确认信 | 同一服务均为 $19 一次、30 天、无自动续费，起止、频率、缺货和退款说明一致。$39 无变化 | 本阶段不适用 | — |
| C03 | P0 | 在测试环境执行成功、取消、失败、重复通知、退款和到期 | 一单至多一份有效权益，无授权不发信。退款或到期后不产生新任务，测试单与正式单隔离 | 本阶段不适用 | — |
| C04 | P0 | 两个测试收件人设置不同偏好，并交叉加入未知、冲突、重复和关闭记录 | 不串发、不泄露其他收件人。确认发送前重新核实，零失效、零重复、零违反硬条件的推荐 | 本阶段不适用 | — |
| C05 | P0 | 演练退订、偏好修改、退信、删除请求和服务中断 | 确认后阻断相应投递，删除范围与保留说明一致。关闭新增购买后仍可履约或退款，有支持联系人 | 本阶段不适用 | — |
| C06 | P0 | 全部岗位服务降级后重复原站购买和查询 | 不会跳入新 SKU，不误删原订单，不影响政策 feed 和已有下载。留存脱敏记录 | 本阶段不适用 | — |

## 验收历史

2026-12-18｜RN-SUPPLY-01.1 集中验证整改通过。research/rn-supply/QA-01.1.md：P0-01 语义漏洞修复（远程/RN 证据互换、Compact accepted 误标 required、过期截止仍有效），P0-02 12 项反例测试通过，40 verified / 6 pending / 1 rejected；历史快照 2026-12-17、2026-12-18 保留。

2026-12-18｜M5.1 招聘数据系统开发与自测完成，待独立验收（未部署、未 push）。交付 docs/jobs/M5.1-QA.md 等 7 份文档与数据系统代码；72 项 Python 测试 + 10 项前端 JS harness 全通过；实时复核 47 条（38 verified / 6 pending / 2 expired / 1 closed）；增量发现实测 4 轮（m51-discover-01/03/04/05，最终 pending 84 含 78 条新发现待标注、rejected 363）；B01–B10 固定时钟、C01–C12 运行测试全部通过；验收期间修复 6 项缺陷（见 M5.1-QA.md §E），最终测试 74 项 Python + 10 项 JS 全通过；原站 test_data_gates / test_gates 31 / test_release_gates / test_playbook_gates 7 / check_links 均通过。

2026-12-18｜M5.1 独立验收结论 PARTIAL：通过项（38 有效岗位、10 雇主、47.37%、证据存在、74/74 Python、10/10 JS、74 哈希一致、执照分类已修正）保留；未通过项转 M5.1.1 专项整改：P0-01 关闭后公开数据未即时撤下、P0-02 历史回滚恢复已关闭岗位、P0-03 定时运行顺序不可靠；P1-01 缓存一致性、P1-02 人工维护成本、P1-03 自动化测试覆盖。

2026-12-18｜M5.1.1 发布一致性与自动更新专项整改完成，待独立验收（未部署、未 push、未启用生产定时、未改支付/商品、未删历史证据）。交付 docs/jobs/M5.1.1-QA.md、M5.1.1-Publish-Consistency.md、M5.1.1-Operations.md、M5.1.1-Maintenance.md、M5.1.1-Test-Results.json、M5.1.1-Verification-Manifest.json；新增 44 项 Python 测试（总计 118 Python = M5.1 回归 74 + 新增 44）与 7 项 JS 用例（总计 17）全通过；真实公开数据 38 岗位 / 10 雇主 / 状态 ok，撤销账本 version 1（7 条撤销），state-link 已建立；真实周期 m511-cycle-01 日志 status=ok（本地步骤，联网 discover/reverify 跳过）；原站回归 test_data_gates 14、test_gates 31、test_playbook_gates 7、test_release_gates 6 全部通过，site/build.py 375 页/374 URL/14 feed 不变，check_links PASS；84 条 pending 完成分类（auto_exclude 11 / auto_enrich 40 / auto_recheck 1 / human_review 30 / human_required 2），20 条样本实际取证复核（18 条实时抓取 53 请求全部 HTTP 200，真人耗时未实测）。

2026-12-17 20:49 +08:00｜QA-M0 通过。原证据 .tmp/v2/M0/M0-report.md，复测 .tmp/v2/QA-M0/run0.log 至 run9.log、matrix/。Windows，Python 3.13.12、Node 24.22.1，ddcfc3a 独立索引副本。§08 九条命令及引文回验均退出 0，站点测试 31/31。15,606 唯一组合 JSONL 逐字节一致。544 份清单文件、447 份快照哈希无误。374 份已归档 GET 响应体及记录通过，三份 sitemap 集合一致。独立重建 391 文件仅 favicon.svg 换行不同，授权包 28、商品 5 文件均一致。

生产包 run 50002354189 校验通过，查询脚本和数据统一换行后与本地一致。控制台存档对应 b8c4c75b-41ab-48b8-9208-bfad6690a693，上一版 bbb64187-9a49-47c9-8c25-7140f18571fd 仅为候选。发布前重新确认可恢复部署。git ls-remote 实查远端 main 为 9ba97a3，补丁含 5 提交，本机 origin/main 仍为 ddcfc3a。移动模拟首页 LCP 中位 5.908 秒，A20 待复测，真实 p75 INP 未验。无需收集生产密钥值。此次未重新抓全站、未执行回滚，未放行 A/B/C。

2026-12-18｜M1 首页信息架构与视觉重构（M1.1 + M1.2）开发、自测、回归与交付文档完成，待独立验收（未推送、未合并 main、未部署生产、未启用生产定时、未改 $39 商品与支付、未开启 $19 招聘提醒）。分支 feature/v2-homepage 由 a072222 创建并合并 origin/main（9ba97a3）得基线 7761065，无冲突保留招聘成果与 Twelve Tools / Findly 外链规则。交付 docs/M1/M1-QA.md、M1-Design.md、M1-SEO-Diff.md、M1-Test-Results.json、M1-Performance.md、M1-Verification-Manifest.json、M511-Final-Fixes.md、M1-Browser-Audit.json、visual-review.html 与 screenshots/ 15 张必需截图（另 15 张补充截图）。新增 tools/test_m1_homepage.py（28 项）与 tools/capture_m1_screenshots.py；Python 204 项（M1 28 + data_gates 14 + test_gates 31 + playbook 7 + release 6 + jobs 118）与 JS 17 项全通过，checker 回归 15,606 组合通过，check_links PASS，构建 375 HTML / 374 URL / 14 feed 不变。五视口（1440×900、1280×800、768×1024、390×844、360×800）× 10 页面横向溢出 0；移动菜单打开/Escape/焦点归还、无 JS 路径、查询深链与 6 预设、首页内联查询、招聘 off/sample/live/error 四态均经 Chrome 实测。SEO：仅首页 Title/Description/H1 与 sitemap 首页 lastmod（2026-12-15→2026-12-18）变化，canonical/robots/llms/feed 不变，373/375 页正文逐字节一致；更新 test_gates test_29 的 lastmod 条目计数 7→8 并注明原因。性能：限速移动 LCP 中位 1,380 ms（改版前 1,336 ms，目标 ≤2,500 ms）、CLS 0、传输字节 330,169→365,145（+10.6%）；真实用户字段指标 NOT TESTED。M5.1.1 收尾：Windows 运行锁修复（_pid_alive 改用 OpenProcess + GetExitCodeProcess，提交 924851d）经 Windows 全套测试通过；完整周期 m1-fullcycle-01 真实运行 status=ok（659.55s、141 请求 0 错误、发现 474 列表新增 4 均 rejected、核验 47→38 verified/6 pending/2 expired/1 closed、store 492、发布 38 条/10 雇主、quality critical 0）。

2026-12-18｜M1.3 首页视觉精修、查询体验及招聘数据一致性整改开发与自测完成，待独立验收（未推送、未合并 main、未部署生产、未启用生产定时、未改 $39 商品与支付、未开启 $19 招聘提醒；生产 `data/site.json` `jobs.mode` 仍为 `off`）。在 feature/v2-homepage（基线 d384f19）完成 P0-01 与 P1-01~P1-05：删除 `load_live_jobs()`，live 模式首页静态 HTML 仅保留容器/说明/noscript，运行时经同源 `/api/jobs/remote-rn`（M5.1.1 `public_api.public_response` 读时核验）读取，首页与 `/jobs/remote-rn/` 共用 `site/static/jobs/jobs-validity.js` 核验核心；首屏重复表达 independent 3→1、official status 2→0、50 states and DC 2→1，H1 桌面 3 行孤词→2 行末行 4 词；查询器初始结果容器隐藏（0×0，改版前 157.8px 占位框），两州选择框 top/bottom 差 10.75→0px，提交后 `scrollIntoView({block:'nearest'})` 仅在不可见时滚动；移动端查询按钮底部 390×844 823.6→593px、360×800 848.4→616.3px、320×700 929.0→664.9px；目录六行状态条 left/right/width 极差 48.59/105.62/57.03→0/0/0px，区段按 51 辖区真实计数 `flex:count 1 0`（零值不渲染）。新增 `tools/test_m13.py`（22 项）、`tools/test_m13_home_js.js`（18 项 H01–H18）、`tools/serve_m13.py`（本地同源静态+读时接口验证服务器）、`tools/capture_m13.py`、`tools/build_m13_docs.py`；更新 `tools/test_m1_homepage.py` 6 项旧设计断言、`tools/jobs/tests/test_time_boundaries.py` B06 读取范围扩展到共享核验核心（`now >= vu`、`now >= lv + TTL_MS` 等断言字符串不变，未弱化任何既有断言；`test_gates.test_26` 的 `Example:` 与 `verified state-compact records` 计数通过恢复/调整可见文案满足）。交付 `docs/M1.3/`：M1.3-QA.md、M1.3-Test-Results.json、M1.3-Layout-Metrics.json（6 视口 before/after getBoundingClientRect 实测 + 招聘场景）、M1.3-Jobs-Consistency.md、M1.3-SEO-Diff.md、M1.3-Verification-Manifest.json（39 文件 + 17 截图 SHA-256）、screenshots/ 17 张（before 基于 d384f19 独立构建，after 基于本轮真实构建）、visual-review.html。回归 13 条命令全部退出码 0：test_data_gates、test_gates（31/31，CHECKER_MATRIX 15,606 = no 4504 / not-yet 4274 / same_state 306 / yes 6522）、test_playbook_gates、test_release_gates、test_m1_homepage 28/28、jobs unittest 118/118、jobs js_harness 17/17、test_m13 22/22、test_m13_home_js 18/18、checker_regression before/after 逐字段一致（除输入路径元数据）、check_links PASS、build 375 HTML / 374 URL / 14 feed。浏览器实测：live 禁 JS 岗位 0 条且无实时标题/申请词；live 正常 3 条真实岗位（接口 200 ok 38 条/10 雇主，Cache-Control public, max-age=30, must-revalidate）；关闭岗位后 online 强制刷新消失（API 38→37）；已打开页面到期 14.7s 自动撤下；publish+rollback 后已关闭岗位不复活（restored 37/target 38）；接口 503 时同页查询器正常；off 零招聘请求；sample/live 语义区分；溢出矩阵 7 视口×10 页面=70 组合 0 溢出；200% 缩放（720×450、640×400）与字体 24px 偏好无溢出且结果完整可见；移动菜单 Enter/Space/Escape/触摸与焦点归还通过；滚轮/触摸/原生下拉正常。SEO：374 sitemap URL 与 lastmod 逐条不变，首页/查询页 Title/Description/H1/Canonical/JSON-LD 不变，373 个 HTML 与全部导出/feed/robots/llms 字节一致；仅 index.html、tools/checker/index.html、_headers、assets/checker.js、assets/site.css 变化并新增 assets/home-jobs.js、assets/jobs-validity.js。J10：生产静态托管无法提供读时接口，保持 `jobs.mode=off`，剩余依赖 M5.2 Pages Functions/运行时 API 已在 M1.3-Jobs-Consistency.md §4 说明。未测项：真实移动设备、真实读屏器、生产 Functions 接入、跨浏览器视觉回归（BLOCKED/NOT TESTED 已标注）。

2026-12-18｜M2.3 招聘筛选准确性与页面体验专项整改开发、自测、真实浏览器复测与文档交付完成，待独立验收（分支 feature/v2-remote-rn-jobs，基线 fc24024 / tag m2.3-baseline；仅本地提交，未推送、未合并 main、未部署生产；data/site.json jobs.mode 仍为 off，未启用生产招聘 API/自动调度/$19 提醒，未改 $39 商品与支付）。P0-01：基础执照结论 compact_rule（required/accepted/not_accepted/unclear，冲突 compact_conflict 独立）与 compact_preferred 布尔独立存储展示；真实 38 条基础分布 required 4 / accepted 22 / unclear 12，preferred 独立 2（centene:1676761 accepted+preferred、elevance:JR212506 unclear+preferred）；accepted 筛选 22（含 1676761）、preferred 筛选 2、unclear 筛选 12（含 JR212506）、accepted+preferred 23 去重；卡片主结论真实基础结论并独立显示 “Compact preferred (not required)”；questionsFor 仅基础 unclear/conflict 生成执照询问（license_unclear 12、license_preferred 0、1676761 无执照问题）；筛选项动态计数 4+22+2+12=40>38。P0-02：新增 tools/jobs/residence.py（50 州+DC 全称/缩写/别名、逗号分号连接词、排除优先、NLC 仅 data/compact-states.json 中 40 个 active 成员、地区/通勤限制保留原文、普通英文词 IN/OR/ME/HI/OK 不作州码、不从注册地址/地点标签/患者州/执照州/时区/Remote 推导、模糊措辞 fail-closed）；public_fields 30→36 增加 residence_scope/allowed_residence_state_codes/excluded_residence_state_codes/residence_restrictions_text/residence_evidence/residence_parse_status，publish.validate_payload 校验枚举与州码；真实快照 parsed 23（listed_states 17、nlc_states 3、all_us_except 3）/ not_stated 15 / ambiguous 0；21 条反例矩阵（tools/jobs/residence_cases.py M01–M21）21/21 通过；浏览器选 CA 4 条、选 AK 0 条（Oscar 排除 9 州）、WA+Elevance 1 条（JR212506 Seattle 通勤限制折叠显示）、accepted+TX 3 条。P1-01：真实 Chrome CDP 实测首条职位 top 桌面 1440×900 762.91→521.75px（≤620）、笔记本 1280×800 762.91→520.97px（≤600）、移动 390×844 605.16→481.36px（筛选面板默认收起）、360×800 623.91→511.05px，六视口（含 768×1024、320×700）无横向溢出；删除重复 eyebrow，intro 227.13→136.77px，保留面包屑/唯一 H1/用途说明/38 verified openings·10 employers/最近核验日期/覆盖说明/核验方法与执照查询入口及全部筛选控件；未选条件时 Clear all 隐藏。P1-02：卡片 .rn-key 统一 4 列（≤900 两列、≤600 单列），长标题/长雇主名不挤压关键字段，执照与居住限制不截断。新增专项测试 32 项（要求 ≥25）：test_m2_jobs_js R18–R34 17 项、test_m2 test_19–test_22 4 项、tools/jobs/tests/test_m2_residence.py 11 项；既有测试按新数据合同调整断言（R02/R03/R06/R08/R10/R13/R15/R16、test_10 30→36 字段）未删断言。回归：test_m2 22/22、test_m2_jobs_js 34/34、test_m2_timeout_js 13/13、test_m1_homepage 28/28、test_m13 22/22、jobs discover 135/135、jobs js_harness 17/17、test_m13_home_js 18/18、data_gates 14/14、gates 31/31（15,606 组合不变）、playbook_gates 7/7、release_gates 6/6 全部退出码 0；默认/off/sample/live 构建通过（375 HTML / 374 sitemap URL / 14 Atom），check_links PASS，checker_regression exit 0。交付 docs/M2.3/：M2.3-QA.md、M2.3-License-Matrix.md、M2.3-Residence-Matrix.md、M2.3-Test-Results.json、M2.3-Layout-Metrics.json、M2.3-Verification-Manifest.json、visual-review.html、screenshots/ 17 张（整改前 4 + 整改后 13，headless Chrome CDP 真实渲染）；SEO/生产保护保持：374 sitemap 不变、招聘页 noindex,follow + 自指 canonical、不进 sitemap、无独立详情 URL/JobPosting、无 $19 独立价格、政策 Atom 不变。未测：真机移动/读屏器/Firefox/Safari、生产接入与部署（仍 off）。

2026-12-18｜M3 独立验收遗留整改完成并推送 origin/feature/v2-policy-jobs-integration（a762a17）：① 招聘接口可信度（jobs-validity.js 共享 evaluatePayload，21 类 payload/12 类不可信条件，checker/home/remote-rn 统一严格校验）；② NLC yes/no/not-yet 中性业务入口（sample/live 文案与禁用词约束）；③ checker 回归结构化 HTML 解析 + M0 基线逐项比较（15,606 组、三模式、16 API 状态、sample 2,550 入口、基线差异 0）。17 条 M3 最终回归全部 EXIT=0。M4 候选分支 feature/v2-release-candidate 完成 A01–A20 自测（P0 未决 0）、A21 待站长执行；修复项：查询器无 JS 提示（build.py noscript）、live 招聘页首轮 CLS 0.364（site.css + remote-rn.js + build.py 加载态预留首屏高度，复测 CLS 归零）并全套重跑；输出 docs/M4/ 19 项（候选包 SHA256 见 release-candidate/SHA256SUMS.txt）；未推送 M4 分支、未合并 main、未部署生产、未改支付/DNS/调度，待独立验收。

## M4.1 最终发布候选校准状态（2026-12-18，待站长与 ChatGPT 独立确认）

- **M4 归档**：`feature/v2-release-candidate` 已推送至 `origin`，本地=远程 HEAD `656fbb36b2aa6ccd37a3bb8a0c3672021fca5db2`；M4 原候选 ZIP（`fb4028a20147614d2ea90949be589dea969dc7e29e5e8e933358e5eca92de90a`）及 `docs/M4/` 全部证据未改动。
- **M4.1 代码**：`f42ec77`（生产商业门禁 + sample 研究样例文案校准）→ `8e028cc`（候选构建/静态/预览/浏览器验收工具）→ `3966ca0`（release 模式契约门禁 + 工作流 `COMPACT_JOBS_MODE` 接线）。分支 `feature/v2-release-candidate`，未合并 main、未推送 main。
- **构建校准**：off 375 HTML / sample 376 / live 376；三模式 Sitemap 均 374 且 URL 集合与 M4/M0 基线一致，Feed 14；sample/live `/jobs/remote-rn/` 存在、`noindex,follow`、不入 sitemap、无 API（sample）/ 无嵌入岗位数据（live）；三模式 Approved `$39` 购买链接可用、无禁用占位、无 `$19`；7 份公开导出与 M4 逐文件哈希一致；静态审计 24/24。
- **商业门禁**：`tools/production_commerce_gate.py` + `site/build.py`（`COMPACT_RELEASE_BUILD=1` 前置/后置/模式三重门禁）+ `deploy.yml` 发布构建与独立 gate 步骤；Approved URL `https://creem.io/product/prod_5NCAGEFewuqcDvPIQoaggp`（GitHub Actions variable + 生产 pricing 公开链接一致）；35/35 门禁测试 PASS；原有 `test_gates` 31/31（15,606 组合）、`test_m3` 15/15、`check_links` PASS。
- **候选包**：`docs/M4.1/release-candidate/compact-index-v2-off.zip` SHA256 `447fa5847fb01dd8a5c330ff344c25ceabc5bfd182a44b9019dceaa32ebbe804`；`compact-index-v2-sample.zip` SHA256 `8c5d8cd53bed056fa31533a741581f7b3396fee2fbf9f2dfb221053712432280`；ZIP 根目录含 `index.html`（无 `site-dist/` 前缀），逐文件 SHA256 校验通过；live 仅本地验收清单 `docs/M4.1/live-local-manifest.json`。
- **独立预览**：Cloudflare Pages preview 部署 `b8fb17af-674e-443e-8392-620e98969884`，分支 `v2-sample-preview`，提交 `3966ca01`；地址 https://b8fb17af.compact-index.pages.dev（别名 https://v2-sample-preview.compact-index.pages.dev）；预览专属 `_headers`（全站 `X-Robots-Tag: noindex, nofollow` + `X-Preview-Environment`）与 `robots.txt Disallow: /` 未进入候选包；生产部署仍 `b8c4c75b-41ab-48b8-9208-bfad6690a693`（`9ba97a30`），生产关键页面哈希部署前后一致、`/jobs/remote-rn/` 仍 404。
- **验证**：预览全量 URL 审计 377/377 通过（374/374 Sitemap URL HTTP 200 且 Title/Canonical 正确、招聘页 200、`/jobs/` 与随机路径 404、全部响应带预览隔离头）；真实 Chrome 浏览器检查 39/39 通过、53 张四视口截图；全部门禁/回归/静态证据在 `docs/M4.1/` 与 `docs/M4.1/evidence/`。
- **未完成/待裁决（未标通过）**：A21 真实用户测试 0/5（已交付 `docs/M4.1/User-Test.html`，需站长执行或书面豁免）；iOS Safari/Android Chrome 真机与读屏器 NOT TESTED；真实用户 INP 待上线后采样；真实 Creem 交易未测（本轮禁止）；正式生产发布、合并 main、设置 `COMPACT_JOBS_MODE=sample` 均未执行。M4.1 结论 **CONDITIONAL GO（进入站长与 ChatGPT 独立确认）**。


## M4.1.1 最终发布前专项整改进度（2026-12-19，待 ChatGPT 最终独立验收与站长上线授权）

- **依据**：ChatGPT 完成 M4.1 独立验收，工程主体通过；本次仅修复两项问题，不扩大范围。基线 `7d759f9e83bfefab4baf6fc2d6e5d3321f842d5f`，代码/测试提交 `abbceb3e2083878a20153e148e82f1da96ccba01`（分支 `feature/v2-release-candidate`）；文档提交见本分支 HEAD。未合并 main、未推送 main、未改生产 GitHub 变量、未部署生产、未开启 live/定时任务、未开放 `$19`、未真实支付、未伪造测试、未豁免 A21、未改写历史。
- **修复 ① A21 判定逻辑**：`docs/M4.1/User-Test.html` 改为按参与者独立判定（同一人三项全过才计入完整通过），任务显式状态 `未测试/通过/失败/超时`（矛盾记录判“记录不一致”）；T1 须同时说明两个核心用途（跨州执照政策与路径查询 + RN 招聘要求比较）；误解三态 `已检查无误解/存在误解/尚未检查`；仅备注/部分填写/未完成误解检查不计入完成；PASS 需 5/5 完整记录、完整通过 ≥4、已确认误解 0、缺失必测记录 0；JSON（`compact-index-a21-m411`, v2）与 CSV（15 行）同源判定；旧键 `compact-index-a21-m41-v1` 只读迁移至新键 `compact-index-a21-m411-v1`，缺失字段标“待补充”不自动通过；自动化夹具走 `?fixture=1` 独立键 `compact-index-a21-m411-fixture` 且导出 `fixture:true`；新增移动端观察 4 项（不提示入口、不参与 PASS）。真实 Chrome 复测含 5 人全过 PASS、4 人全过+1 人失败 PASS、各任务 4 人过但仅 2 人完整通过 FAIL、4 人完成+仅备注 PENDING、缺失任务/缺失误解检查 PENDING、5.0/10.0 边界与 5.1/10.1 不一致、超时/负数/空值/非法时间、关键误解 FAIL、导出 PASS/FAIL/PENDING 一致、真实表单录入/刷新恢复、旧记录迁移、夹具隔离，共 51 项。
- **修复 ② 生产模式保护**：`.github/workflows/deploy.yml` 构建前新增 `Validate production release jobs mode`（`id: jobs_mode`，`vars.COMPACT_JOBS_MODE` 仅此处读取；未设置→`off`、明确 `sample`→允许、`live`/`examples`/非法值→退出 1 并输出原因，后续构建与 `deploy-pages` 不执行）；构建步骤使用 `steps.jobs_mode.outputs.mode` + `COMPACT_RELEASE_BUILD=1` + `COMPACT_PRODUCTION_RELEASE=1`；构建后 dist gate 带 `COMPACT_PRODUCTION_RELEASE=1` 复验产物与模式；`tools/production_commerce_gate.py` 新增 `resolve_production_jobs_mode`、CLI `--production-mode`、`check_release_mode` 生产通道拒绝 `live`（退出码 4）。本地 `live` 构建与现有测试保留（live 本地退出 0、376 HTML；生产通道 live 退出 4）。M5.2 开放 live 需解除的限制写入 `docs/M4.1/M4.1-Production-Runbook.md` §1.1。
- **验证**：`tools/test_m411.py` 专项 **100/100 PASS**；`tools/test_m41_gate.py` **39/39 PASS**；`tools/test_gates.py` **31/31 OK**（15,606 组合）；`tools/test_m3.py` **15/15 OK**；`tools/check_links.py` PASS；off（375 HTML）/sample（376）/live 本地（376）构建通过；生产通道 live 构建被拒；正文与证据 `docs/M4.1.1/M4.1.1-QA.md`、`docs/M4.1.1/M4.1.1-Test-Results.json`、`docs/M4.1.1/evidence/`。
- **候选包/预览/生产未变**：off ZIP `447fa5847fb01dd8a5c330ff344c25ceabc5bfd182a44b9019dceaa32ebbe804`、sample ZIP `8c5d8cd53bed056fa31533a741581f7b3396fee2fbf9f2dfb221053712432280` 未变，全新 off/sample 构建与 ZIP 逐文件 SHA256 一致（395/395、396/396）；预览部署 `b8fb17af-674e-443e-8392-620e98969884`（`v2-sample-preview`）保留未重部署，预览内容与本轮全新 sample 构建一致；生产部署仍 `b8c4c75b-41ab-48b8-9208-bfad6690a693`（`main`/`9ba97a30`），生产关键页面哈希与 M4.1 基线一致、`/jobs/remote-rn/` 仍 404。
- **同步更新**：`docs/M4.1/M4.1-Final-QA.md`、`M4.1-Commerce-Gate.md`、`M4.1-Production-Runbook.md`、`M4.1-Verification-Manifest.json`。**未完成/待裁决**：A21 真实用户 0/5（未伪造未豁免）、真机/读屏器 NOT TESTED、真实 INP 待上线后采样、真实 Creem 交易未测；M4.1.1 结论 **整改范围内 PASS / 整体仍 CONDITIONAL GO（待独立验收与站长授权）**。

## M4 第一阶段生产发布验收（2026-12-19，PASS）

- **结果**：站长授权、M4.1.1 独立验收 PASS 后完成生产发布。`main` = `0520d238f17a3ed14b6882717a9513a1ab405de2`；生产 Cloudflare Pages 部署 = `77deb5d2-ce39-4a64-8112-49ce7f2bc3ca`（别名 `https://compactindex.com`）；上一生产部署 `b8c4c75b-41ab-48b8-9208-bfad6690a693` 保留为回滚目标；`COMPACT_JOBS_MODE=sample`。
- **上线门禁**：CI run 50435489151 全成功（构建、商业/模式门禁、静态 gates、链接检查、deploy-pages）；此前失败根因（sample 模式下 `test_01/test_02/test_06/test_17` 对页数/覆盖/州码假设）已由 `95ef0ea` 修复并重建候选包（`0520d23`）。
- **生产验收**：URL 审计 375/375（374 sitemap 200 + `/jobs/remote-rn/` 200 `noindex,follow`；`/jobs/` 与 `/api/jobs/remote-rn` 404）；sitemap 374、feed 14；商业入口审计 42/42；真实 Chrome 40/40 + 54 张截图；生产 375 页与 CI 工件逐字节一致；`$39` Approved URL 正常、`$19`/Alerts 未出现。
- **未通过/未测**：A21 真实用户理解测试 **0/5 PENDING**（未伪造未豁免，转上线后跟踪）；iOS Safari/Android Chrome 真机与读屏器 NOT TESTED；真实 INP 待上线后采样；真实 Creem 交易未测；未执行回滚。

## M5.2 第一单：B01 供给复核 + 差距审计 + 同域 Function 与隔离预览（2026-12-19，隔离验收 PASS）

- **分支**：`feature/v2-m52-live-jobs @ 0e5c98845be2db61008f005fcfce5ffeb9837e72`（代码 `cb4a50c23c8decfafdf6a4e118b86015561b4907` + 文档/证据 `0e5c988`）；`main` 未动（仍 `0520d23`），生产部署仍 `77deb5d2`，`v2-sample-preview` 未动。
- **B01（2026-12-19）PASS**：周期 `m52-b01-20261219-01` 1280.64s；47 目标复核（28 verified / 6 pending / 2 expired / 11 closed）；有效岗位 28、有效雇主 8、最大单家 Centene 16 条 = 57.14%、重复 0；调查雇主 34（今日 live 14 + discovery_only 20，19 ok / 1 manual_only）；人工复核预计 33.4 分钟（估算，非实测人工计时）；硬门槛全部满足。证据 `docs/M5.2/B01-2026-12-19.md`、`.json`、`-jobs.csv`、`-extra-employers.json`。
- **差距审计**：历史 P0 a–d 中 a/b/c 在 main 完整存在，d（前端到期撤下/5 分钟刷新/10 秒超时/切回前台重验/晚到不覆盖/三态）发现缺口并修复 `site/static/jobs/remote-rn.js`；新发现并修复源健康误判（404/410 关闭岗位不应计为源失败）。见 `docs/M5.2/M5.2-Gap-Audit.md`。
- **Function / 同步**：`functions/api/jobs/remote-rn.js`（精确路由、读时 48h/截止/撤销过滤、36 字段白名单、503 `no-store`、405）；`tools/jobs/cloudflare_sync.py`（单 key 原子 sync / previous 回滚 / manifest）。`wrangler.toml` 仅预览绑定 `JOBS_SNAPSHOT`；生产无绑定。
- **隔离预览**：`v2-m52-live-preview`，部署 `91a7d922-77a0-4946-947f-13ae096670d2`，URL `https://v2-m52-live-preview.compact-index.pages.dev`；B02–B06 实测 PASS（API 200 头齐全、28 条 ok、0 内部字段泄漏、HEAD 200/POST 405、`/jobs/remote-rn/` `noindex,follow`、sitemap 374 不含 jobs、feed 14、全站预览隔离头与 noindex、三态截图与申请链接 28/28+canonical 28/28 200、KV 回滚演练通过）。证据 `docs/M5.2/preview-B06-evidence.json`、`preview-UI-evidence.json`、`preview-rollback-drill.json`、`B05-apply-links-check.json`、`screenshots/`。
- **测试**：run_all Python 118/118 + JS 17/17；Function 18/18；sync 7/7；p0 11/11；`test_m41_gate` 39/39；`test_m411` 103/103；`test_gates` 31/31（15,606 矩阵）；`test_data_gates --ci` 14/14。证据 `docs/M5.2/M5.2-Test-Results.md`、`docs/M4.1/release-candidate/`、`docs/M4.1/live-local-manifest.json` 等。
- **未测（NOT TESTED）**：真实 48h/截止时钟线上等待（当时）、真实 5 分钟/切前台等待、生产 live 端到端、真实人工复核计时、manual_only 雇主、旧 `test_m2_jobs_js.js` 历史夹具失效。

## M5.2 第二单：生产 live 工程就绪（2026-12-19，待总指挥独立工程验收）

- **分支**：`feature/v2-m52-live-jobs`；工程/门禁/文档提交 `608f7011d948136a836bbbdf57db9c66f8bad21f`（随即提交 M4.1 候选重建 + 测试常量）。`main` 未动仍 `0520d23`；生产部署仍 `77deb5d2`；`COMPACT_JOBS_MODE` 仍 `sample`；未创建生产 KV、未开启定时任务。
- **按模式 `_routes.json`**：`site/build.py` 调共享契约 `production_commerce_gate.routes_config`：`live` = `{"version":1,"include":["/api/jobs/remote-rn"],"exclude":[]}`；`off`/`sample` = `{"version":1,"include":["/__jobs-api-disabled__"],"exclude":[]}`（schema 合法、不命中 API，静态 404 而非 Function 503）。`tools/build_m52_preview.py` 只校验 live 契约不重写（预览清单 SHA 不变 `f6bde841…`，397 文件）。
- **门禁升级**：`tools/production_commerce_gate.py` 允许生产 `off`/`sample`/`live`（`examples`/非法值仍拒绝）；`check_release_mode` 校验三模式 HTML/岗位页契约/`_routes.json` 严格匹配/`functions/api/jobs/remote-rn.js` 存在/禁中间件/禁预览头/禁 sitemap 收录 `/jobs/`；`$39`/禁 `$19`/禁 Alerts 保留；`site/build.py` 移除 live 硬阻断；`.github/workflows/deploy.yml` 守卫名称与说明更新为 off/sample/live；`wrangler.toml` 生产 KV 仅注释模板（不写预览 id）。
- **云端真实时钟过期实测 PASS**（预览 KV 单 key 临时 1 条 20s 窗，`docs/M5.2/preview-cloud-expiry-drill.json`）：到期前 200 `status=ok,total=1`，`Cache-Control max-age=10 → 7` 动态收紧；过点后 200 `status=empty,total=0,valid_until=""`，`Cache-Control: public, max-age=0, must-revalidate`；恢复后 200 `status=ok,total=28,employer_count=8`、`max-age=30`，无内部字段泄漏。
- **模式隔离实测 PASS**（本地 wrangler pages dev + `functions/` 共存，`docs/M5.2/routes-mode-isolation-evidence.json`）：off/sample 的 `/api/jobs/remote-rn` 均为真实 404 静态页（非 503），`/`、`/pricing/`、`/tools/checker/` 200；live 的 API 进入 Function（本地无 KV → 503 JSON 带 Function 头）证明路由按模式生效。
- **测试**：`run_all` 118/118 + 17/17；`test_m52_function.js` 18/18；`test_m52_sync` + `test_m52_p0` 18 tests OK；`test_m41_gate` 57/57；`test_m411` 106/106；off/sample/live 三模式分别构建后 `test_data_gates --ci` 14/14 与 `test_gates` 31/31（15,606 组合一致）。
- **候选包重建**：从 `608f7011` 干净树重建（`working_tree_dirty=false`）：off ZIP `93264253268931bcde19bb12bc447e7f44fd1f2d2f1686c25ab29639c1b7c454`（396 条目）、sample ZIP `54f5722b74bcd450cf50e1b97e280d6775487a08402d04d26d18f2171f61ce3b`（397 条目，含 `_routes.json`）；live 本地清单 397。
- **文档**：新增 `docs/M5.2/M5.2-Production-Runbook.md`（授权 A/B 拆分、生产 KV 创建与绑定、首次同步、15 分钟冒烟、三级回滚、连续 48h 降级、单雇主占比监控与扩源建议）；`docs/M4.1/M4.1-Production-Runbook.md` §1.1 注明由 M5.2 Runbook 承接；`docs/M5.2/M5.2-Architecture.md` 更新路由契约。
- **待授权**：授权 A（生产 live 上线：创建生产 KV、绑定、合并 main、`COMPACT_JOBS_MODE=live`、部署与冒烟）；授权 B（定时采集/同步调度）。**A21 仍 0/5 PENDING**。

## M5.2 授权 A 生产验收 PASS（2026-12-19，main 1d7e64f / 部署 855ea5b3）

- **生产验收 PASS**：`main @ 1d7e64f451453014f9ca6b996ff46fc9c59e8c8b`、生产部署 `855ea5b3`（授权 A 生产 live 上线验收记录；本单分支未触碰 main、未触发任何生产部署）。
- **生产 KV 基线**：`https://compact-index.pages.dev/api/jobs/remote-rn` 返回 200 `status=ok,total=28,employer_count=8,generated_at=2026-12-19T04:28:28Z`；本单全程未写入生产 KV（`a48e5b42…`）。
- **下一步**：授权 B（每日采集与生产 KV 同步调度）待站长批准，Runbook 与脚本已就绪。

## M5.2 第三单：授权 B 调度工程准备 + 非 Centene 官方源扩充（2026-12-19，待总指挥独立验收）

- **分支与边界**：`feature/v2-m52-schedule-prep`（基于 `main @ 1d7e64f` 创建；未合并/未推送 main，生产部署与生产 KV 未动，未注册任何 Windows 计划任务、cron 或 GitHub Actions schedule，未开放 `/jobs/remote-rn/` 索引，未改 `$39/$19` 商业配置/支付，未向雇主投递）。
- **扩源 PASS**：新增官方授权 ATS 源 **Broadway Ventures**（Greenhouse：`https://job-boards.greenhouse.io/broadwayventures` / API `boards-api.greenhouse.io/v1/boards/broadwayventures`，HTTP 200 无 WAF），`data/jobs/sources.json` 34→35 源（active 12→13）；正式核验 5 条 RN/医疗审核全远程岗位（`restricted_states`：排除 16 辖区、35 allowed / 16 excluded；4 条 `compact accepted`、1 条原文未提 compact 记 `unclear`）。有效岗位 **28→33**、有效雇主 **8→9**、Centene 占比 **57.14%→48.48%**（≤50% 目标）；重复 0、`quality_check critical=0`、官方来源/申请入口/全远程/HTTPS 100%；人工复核预计 **33.4→36.9 分钟**（≤120）；增量机器耗时 **12.37s**（发现 0.66s + 5 条核验 11.71s），折合完整周期约 21.55 分钟。修复 `tools/jobs/residence.py` 将大写州码 `OR`（Oregon）误当连接词删除的问题（新增回归测试 `test_oregon_code_in_exclusion_list_is_preserved`）。证据：`docs/M5.2/M5.2-Source-Expansion-2026-12-19.md`、`.json`。
- **调度封装**：`tools/jobs/daily_sync_job.py`（复用 `run_cycle` 单实例锁，Windows `OpenProcess`/`GetExitCodeProcess` 进程句柄检测，整条流水线持锁；`run_cycle` + 独立 `quality_check`；fail-closed：quality critical>0、重复键、内部字段泄露、非 https、payload 非 ok、B01 最小门槛 <15 岗位/<5 雇主、周期 degraded 均 exit 3 且零 KV 写入；集中度 >55% WARNING、>60% 默认 BLOCKED，配置 `daily_sync.block_on_employer_concentration=false` 时标 `partial` 并输出告警；状态文件 `data/jobs/schedule/daily_sync_state_<env>.json` 记录 `last_valid_supply_at`，>24h WARNING、≥48h CRITICAL 并给 Runbook §6 降级建议且不改 GitHub 变量；生产/预览 KV ID 严格互锁 exit 4；`--dry-run` 完整校验当前本地快照+质量+门禁+payload 构建，零云端写入、不改 store、不更新状态；`--with-cycle` 可附带真实周期；`--skip-cycle` 用于已成功周期后的同步重试；脱敏摘要写 `data/jobs/logs/daily-sync-<run_id>.json`；退出码 0/1/2/3/4）。
- **干跑与演练**：生产 dry-run `python -B -X utf8 -m tools.jobs.daily_sync_job --target-env production --dry-run` → exit 0、`status=success`、`total=33/employers=9`、`max_share=0.4848`、`gates.passed=true`、`sync_attempted=false`、`state_written=false`（摘要 `daily-sync-20261219T084237Z.json`）；另一次带真实周期的干跑恰逢 Workday 申请页维护（返回 `Workday is currently unavailable.`），28 条 Workday 托管岗位 reverify 转 pending，被门禁 fail-closed 拦截 exit 3、零 KV 写入（摘要 `daily-sync-20261219T082416Z.json`），随后从故障前本地快照恢复 33 条健康 store 并清理异常周期撤销条目（本地 gitignored，不涉生产）；预览 KV 真实同步 `--target-env preview --skip-cycle` → exit 0、`sync_ok=true`、写预览 KV（33 条、64505 bytes、`previous_saved=true`、version `sync-2026-12-19T08:44:30Z-a1f7cf9dfed8`），`https://v2-m52-live-preview.compact-index.pages.dev/api/jobs/remote-rn` 返回 200 `status=ok,total=33,employer_count=9`、无内部字段泄漏；生产 API 仍 200 `status=ok,total=28,employer_count=8` 未变。
- **Runbook**：`docs/M5.2/M5.2-Schedule-Runbook.md`（每日 09:30 HKT 建议、PowerShell/schtasks 注册/查看/暂停/恢复/卸载模板、日志与失败处置、≤120 分钟人工复核节奏、M5.3 两周追踪表模板、授权 B 前置核对清单；激活建议：生产 live 满 24h 观察后于 **2026-12-20 15:00–20:00 HKT** 激活，最迟不晚于 **2026-12-21 06:00 HKT**，距首个岗位到期点 2026-12-21 08:00 HKT 留足 ≥2h 应急余量）。
- **测试**：`test_m52_daily_sync` 20/20 PASS；`test_m52_sync`+`test_m52_p0`+`test_m52_daily_sync` 合计 38 tests OK；`run_all` 118/118 + JS 17/17；`test_m52_function.js` 18/18；`test_m41_gate` `pass=true` 无失败；`test_m411` 106/106；`site/build.py` exit 0 → `test_data_gates --ci` exit 0 → `test_gates` 31/31（15,606 矩阵）；新增 Oregon 回归 1/1。未提交 store、原始证据、日志、锁、Token、Account ID 或 `.env`。
- **未测/待授权**：Windows 计划任务真实注册与首次生产定时运行（NOT TESTED，待授权 B）；生产 KV 真实同步（本单禁止）；**A21 真实用户理解测试仍为 0/5 PENDING**；`/jobs/remote-rn/` 索引开放仍待 M5.3 独立授权。

## M5.2 第三单差异整改（2026-12-19，待独立复验）

- **范围**：仅修正独立验收检出的 3 项差异，未重做 Broadway Ventures 扩源与已通过门禁；仍在分支 `feature/v2-m52-schedule-prep` 追加提交，`main`/`origin/main` 保持 `1d7e64f`，未触碰生产 KV、生产部署、GitHub 变量或计划任务。
- **P0 Cloudflare KV 鉴权**：`tools/jobs/cloudflare_sync.py` 鉴权优先级改为显式 token > `CLOUDFLARE_API_TOKEN`（最小权限 Workers KV Token）> 本地 wrangler OAuth（`default.toml`）；wrangler OAuth 路径下 `expiration_time` 已过期或距到期 <120s 时，请求前执行一次受控 `wrangler whoami` 刷新（超时、argv 列表且 `shell=False`、Windows `.cmd` 走 `cmd.exe /d /s /c`、输出脱敏）并重读；`_fetch_account_id()`/`get()`/`put()` 遇 401/403 最多刷新重试 1 次；API Token 不触发 OAuth 刷新；异常、摘要与日志脱敏 `CLOUDFLARE_API_TOKEN`/`Bearer`/`oauth_token`/`refresh_token`。新增 `CloudflareAuth` 离线单测（`test_m52_sync.py`），`test_m52_daily_sync.py` 同步更新 §5-§6 指向与脱敏断言。
- **P1 文档修正**：`docs/M5.2/M5.2-Schedule-Runbook.md` 修正 `--dry-run` 语义（默认跳过 `run_cycle`，仅 `--with-cycle` 才跑真实周期）、把 48h 降级/回滚指向改为 `M5.2-Production-Runbook.md §5-§6`、新增 §9 速查（48h 三步降级、三级应急回滚、授权 B 鉴权推荐方案）；激活时间窗改为生产 live 满 24h 观察后 **2026-12-20 15:00–20:00 HKT**，最迟 **2026-12-21 06:00 HKT**（距 2026-12-21 08:00 HKT 留 ≥2h 余量）。`daily_sync_job.py` 的 CRITICAL 提示文本同步指向 `M5.2-Production-Runbook.md §5-§6`。
- **验证**：`test_m52_sync`+`test_m52_p0`+`test_m52_daily_sync` 52 tests OK；`run_all.py` 118/118 + JS 17/17；`test_m52_function.js` 18/18；`test_m41_gate.py` 57/57；`test_m411.py` 106/106；`off`/`sample`/`live` 三模式分别 `site/build.py` → `test_data_gates.py --ci` → `test_gates.py` 全绿；生产 `--dry-run` exit 0、`sync_attempted=false`、`state_written=false`、33 岗位/9 雇主/48.48%。`test_m2_residence` 中依赖本地 gitignored 真实快照条数的 1 项断言因 M5.2 快照已从旧 38 条变为 33 条而失败（既有环境夹具漂移，非本提交引入；未改测试文件）。生产 API 仍 `total=28,employer_count=8,generated_at=2026-12-19T04:28:28Z`；计划任务仍 `NO_COMPACTINDEX_SCHEDULED_TASK`。

## M5.2 授权 B 正式激活执行（2026-12-19，PARTIAL / BLOCKED）

- **授权与边界**：站长 2026-12-19 17:52 HKT 书面批准授权 B；本单仅合并 main、同步生产 KV、注册并实测 1 次 Windows 计划任务，归档于 `feature/v2-m52-schedule-prep`；未改 `site/`、`functions/`、`wrangler.toml`、GitHub 变量/workflow；未触碰预览 KV、M5.3 索引（`/jobs/remote-rn/` 维持 `noindex, follow`）、`$39/$19` 商业与支付、真实发信/支付；**A21 仍 0/5 PENDING**。
- **步骤 1 PASS**：`main` / `origin/main` = `42a5fa9132fdcf49625aae1a25239e7a14988b44`；`deploy.yml` run `50473873508` 全绿（build-and-verify + deploy-pages）；Cloudflare Pages 生产部署 `b13679f9-00c5-48a1-8974-c08af5ba55bc`；历史回滚参考 `77deb5d2`、`b8c4c75b`、`855ea5b3`。
- **步骤 2 PASS**：同步前生产 KV 基线 28 条 / 8 雇主 / 57.14% / version `sync-2026-12-19T06:23:28Z-178c5c5002b2` / sha256 `9f3f27bf…7be121e6` / generated_at `2026-12-19T04:28:28Z`；生产 dry-run exit 0（`daily-sync-20261219T100549Z.json`）；首次授权同步 `--skip-cycle` exit 0、`status=success`、`sync_ok=true`、`previous_saved=true`、`state_written=true`（`daily-sync-20261219T100555Z.json`），生产切至 33 条 / 9 雇主 / 48.48%，version `sync-2026-12-19T10:05:55Z-a1f7cf9dfed8`、sha256 `b609f0a1…ae35a2d`、generated_at `2026-12-19T08:42:30Z`、`valid_until` 顶层 `2026-12-21T00:00:00Z` / 岗位最晚 `2026-12-21T08:24:16Z`；API 立即 200 `status=ok`、`X-Robots-Tag: noindex, nofollow`、零内部字段泄漏；状态文件 `last_valid_supply_at=2026-12-19T10:05:55Z`。
- **步骤 3 PASS**：注册 `\CompactIndex\JobsDailySync`（TaskPath `\CompactIndex\` / TaskName `JobsDailySync`），State=Ready，每日 09:30 HKT，Action 为 Python 绝对路径 + `-B -X utf8 -m tools.jobs.daily_sync_job --target-env production`，WorkingDirectory `D:\codex\compact-index`，`StartWhenAvailable` / 1h 超时 / `IgnoreNew`，参数零 Token/Account ID/凭据；NextRunTime `2026-12-20 09:30:00`；Runbook §4.1 模板同步改为 `-TaskPath/-TaskName`。
- **步骤 4 BLOCKED（fail-closed，零 KV 写入）**：计划任务首次自动触发 2026-12-19 18:06:48 HKT，耗时 1075.75s，摘要 `daily-sync-20261219T100649Z.json`：`exit=3`、`status=blocked`、`LastTaskResult=3`、`lock.acquired=true` 后已释放、`cycle.rc=0/status=ok`、`quality.critical_issue_count=7`、`verified_count=7`、`verified_employers=2`、`gates.passed=false`、`gates.failures=["QUALITY_CRITICAL"]`、`sync_attempted=false`、`sync_ok=false`、`state_written=false`。根因：`daily_sync_job.execute` 以运行开始时刻 `10:06:49Z` 冻结 `now_dt` 传给 `quality_check.run_check`，完整周期 reverify 在 10:09–10:22Z 更新 `last_verified_at` 晚于 `now`，7 条被判 `invalid_last_verified_at`（critical），且 `effective_status` 对 `last_verified_at > now+5min` 返回 expired，导致独立质量检查仅 7 有效/2 雇主/71.43%。非外部 Workday 维护，未绕过门禁、未改代码/门禁、未重跑伪造同步；失败后复核生产 KV 仍为步骤 2 version/sha256（33 条/9 雇主/48.48%），`sources.json` 运行期改动已还原。
- **步骤 5 PASS**：生产只读冒烟 5/5：`/api/jobs/remote-rn` 200 `status=ok` 33 条/9 雇主/48.48%、`X-Robots-Tag: noindex, nofollow`、零内部字段泄漏；`/` 200；`/jobs/remote-rn/` 200 且 `noindex,follow`；`/pricing/` 200 且唯一 Creem 链接 `https://creem.io/product/prod_5NCAGEFewuqcDvPIQoaggp` 完整不变；`/sitemap.xml` 200、374 条 URL、不含 `/jobs/remote-rn/`。
- **风险/待裁决**：该冻结时钟缺陷不修复时，后续每日 09:30 全量触发预计重复 `exit=3`，`last_valid_supply_at` 不推进（>24h 将 WARNING、≥48h 将 CRITICAL），生产快照岗位最晚 `2026-12-21T08:24:16Z` 到期，须在到期前修复并完成一次成功全量同步。证据：`docs/M5.2-Production/M5.2-AuthB-Activation-2026-12-19.md`。

## M5.2 授权 B 差异热修：周期后时钟刷新 + 计划任务复测（2026-12-19，PASS，待独立终验）

- **范围与边界**：仅在 `feature/v2-m52-schedule-prep` 修复 `daily_sync_job` 周期后时钟冻结缺陷并复测计划任务 1 次完整触发；`main` / `origin/main` 保持 `42a5fa9132fdcf49625aae1a25239e7a14988b44` 未动未推；未改 `site/`、`functions/`、`wrangler.toml`、GitHub 变量/workflow；未触碰预览 KV、M5.3 索引（维持 `noindex`）、`$39/$19` 商业/支付、真实发信/支付；未放宽任何 fail-closed 门禁。
- **热修提交**：`8fbf361f61bf460aed91d84125132dc59a5fd6f0`（`fix(m5.2): refresh wall clock after cycle before post-cycle quality gate`）——`daily_sync_job.py` 入口记录 `fixed_now`，`do_cycle` 后计算 `eval_dt = now_dt if fixed_now else models.utc_now()` / `eval_s = models.iso(eval_dt)`，传入 `quality_fn`/`quality_check.run_check`、`build_sync_payload`、`sync_payload(synced_at=eval_s)` 及状态文件时间戳；显式固定 `now` 保持确定性。新增回归单测 `PostCycleClock.test_post_cycle_wall_clock_refreshes_when_now_not_fixed`、`PostCycleClock.test_fixed_now_clock_does_not_drift_after_cycle`。
- **测试 PASS**：`test_m52_sync`+`test_m52_p0`+`test_m52_daily_sync` 54 tests OK（`test_m52_daily_sync` 22/22）；`tools/jobs/tests/run_all.py` PYTHON 118/118 + JS 17/17、`all_passed=true`；生产 `--dry-run` exit=0、success、34 条/9 雇主/47.06%、`sync_attempted=false`、`state_written=false`（`daily-sync-20261219T105015Z.json`）；运行期改写的 `docs/jobs/M5.1.1-Test-Results.json`、`data/jobs/sources.json` 已还原。
- **计划任务复测 PASS**：`\CompactIndex\JobsDailySync` 于 `2026-12-19 18:50:36` 触发，`19:10:24` 结束（1186.77s），`LastTaskResult=0`、`State=Ready`、`NextRunTime=2026-12-20 09:30:00`，锁已释放；摘要 `daily-sync-20261219T105037Z.json`：`exit_code=0`、`status=success`、`errors=[]`、`cycle.rc=0/status=ok`、`quality.critical_issue_count=0`、`verified_count=34`、`verified_employers=9`、`max_employer_share=0.4706`、`gates.passed=true`、`failures=[]`、`sync_attempted=true`、`sync_ok=true`、`state_written=true`。
- **生产 KV 与线上冒烟 PASS**：新 version `sync-2026-12-19T11:09:44Z-1768380553f8`、sha256 `c1d1ffdfdce8fad77822790a30525602452194f0b159e0f1b38c114d53e37cc6`、66679 bytes、34 条、`previous_saved=true`（`previous_sha256=b609f0a1…ae35a2d`，即步骤 2 的 33 条快照）；状态文件 `last_valid_supply_at=2026-12-19T11:09:44Z`。线上 `/api/jobs/remote-rn` 200 `status=ok`、34 条、9 雇主、Centene 47.06%、`generated_at=2026-12-19T11:09:43Z`、`valid_until` 顶层 `2026-12-21T00:00:00Z` / 岗位最晚 `2026-12-21T11:09:34Z`、`X-Robots-Tag: noindex, nofollow`、零内部字段泄漏；`/` 200；`/jobs/remote-rn/` 200 且 `noindex, follow`；`/pricing/` 200 且唯一 Creem 链接 `https://creem.io/product/prod_5NCAGEFewuqcDvPIQoaggp` 完整不变；`/sitemap.xml` 200、374 条唯一 URL、不含 `/jobs/remote-rn/`。
- **归档**：`docs/M5.2-Production/M5.2-AuthB-Activation-2026-12-19.md` §8（仅推送 `origin/feature/v2-m52-schedule-prep`）。**未测/未授权**：M5.3 索引开放（NOT TESTED）；**A21 仍 0/5 PENDING**；真实发信/支付（NOT TESTED）；预览 KV 未触碰。
