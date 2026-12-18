# M3 QA 与验收证据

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
| 真实浏览器验收 | 🟢 通过 | 51/51 检查通过（124.9s）；6 视口 × 12 页 = 72 格横向溢出 0px；21 张真实 Chrome 截图（15 张指定命名 + 6 张补充）；`visual-review.html` |
| 自动化回归 | 🟢 通过 | 17 条命令全部 EXIT=0；新增 M3 专项 15 Python + 19 JS = 34 项；checker 15,606 组合回归通过；jobs 套件 147 项通过 |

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
| `site/build.py` | 修改 | `checker_jobs_config_script()`（`[data-checker-jobs]` 单一模式配置 JSON，off 返回空串）；`context_jobs_label(mode)`；`nlc_detail_jobs_note()` 四状态文案；首页/查询器插入配置脚本，查询器 live 额外加载 `/assets/jobs-validity.js`；`/compacts/nlc/` `#rn-job-requirements` 插在 `.cta-band` 后；`/compacts/nlc/{state}/` `.detail-context-jobs` 插在 `detail-layout` 后；`/states/` 表格后单一护理行；`/states/{state}/` `details.state-jobs-details` 插在概览后；加州指南 `#after-california-license` 双栏插在 `#scope` 后、CTA 前；Method `#jobs-data`；Dataset 说明；Terms/Privacy 两段；招聘页 intro 内部链接与方法段；`build_llms()` 招聘段；`checker_form()` 新增 Reset 按钮；`site.css` 末尾追加 M3 样式 |
| `site/static/checker.js` | 修改 | `readJobsConfig`、`canShowJobsContext`、`jobsContextMarkup`、`jobsPayloadTrusted`、`jobsAvailable`、`attachJobsContext`、`applyLocation`/`resetForm`（Reset、popstate/pageshow、GET 参数恢复）、`jobsContextSeq` 异步防陈旧；`anchorTag()` 统一输出双引号 href（政策链接与招聘入口共用，供结构化回归解析）；`canShowJobsContext()` 仅 NLC 跨州 `yes`/`no`/`not-yet` 展示 `.result-jobs`，文案按 sample/live 与结果类型区分；`jobsPayloadTrusted()` 复用 `jobs-validity.js` 的 `evaluatePayload()` 严格校验（M4 前整改，取代原单引号绕过与仅 `yes` 实现，见第 8 节） |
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
| M3-01 | off 模式不出现任何招聘入口、`data-checker-jobs` 配置、招聘脚本或 `/jobs/` 链接（全站）；默认构建 375 HTML、sitemap 374 | 🟢 通过 | C07/C07b、P10–P10d、MODE_three_mode_consistency、`test_m3.test_01`、`test_m3.test_15`、`build_off`、`check_links` |
| M3-02 | 查询器上下文入口仅在 sample/live、选择 NLC、已完成有效查询、两州有效且不同、结果正常生成时展示 | 🟢 通过 | C01、C08、`test_m3_js` C01–C14、`test_m3.test_02` |
| M3-03 | sample 文案明示历史研究样例与核验日期；入口位于现有结论/证据/下一步链接之后，不替代原结果 | 🟢 通过 | C01、C01b、`test_m3.test_06`、`test_m3_js` C04–C07 |
| M3-04 | 不出现资格/录用保证文案（`You qualify…`/`You can legally work…`/`These jobs are available…`）；不重复入口 | 🟢 通过 | C01/C08 `bannedInResult=[]`、`resultJobCount==1`、`test_m3.test_05`、`test_m3_js` R04 |
| M3-05 | 非 NLC/同州/仅一州/未开始/无效参数/失败/异常/重置/切换职业或州后清除旧入口不残留 | 🟢 通过 | C02a–C02g、C04a–C04d、C09–C11、`test_m3_js` C08–C14 |
| M3-06 | GET 参数、浏览器前进/后退、刷新恢复；首页与独立查询器共用同一逻辑 | 🟢 通过 | C01b、C05、`test_m3.test_02`、`test_m3_js` C01–C03 |
| M3-07 | Reset 按钮清空表单/结果/上下文/URL query，恢复初始提示；移动端与键盘可用 | 🟢 通过 | C03、`test_m3_js` C12、`checker-mobile.png`、`checker-reset.png` |
| M3-08 | live 入口仅在可信数据可用时展示；10s 超时 / HTTP 503 / 无效负载降级不显示入口且政策结果保留；迟到响应不覆盖 | 🟢 通过 | C08、C09、C10、C11、`test_m3_js` C10–C14 |
| M3-09 | `/compacts/nlc/` 在官方规则/费用/要求/CTA 之后加入紧凑入口，文案说明雇主可能加条件、居住与执照分开、Remote≠全美可工作 | 🟢 通过 | P01、P01b、`test_m3.test_06`、`nlc-overview.png` |
| M3-10 | 其余 5 个协议正文无招聘入口（统一导航除外） | 🟢 通过 | P01c、`test_m3.test_06`、`test_m3.test_05` |
| M3-11 | 51 个 NLC 州详情按 active/implementing/pending_legislation/not_member 给出相符的轻量入口，位于官方证据/状态结论/下一步之后，不推断资格/居住/持照 | 🟢 通过 | P02（TX/MA/MI/CA 四态）、`test_m3.test_07`、`nlc-state-active.png`、`nlc-state-inactive.png`、`nlc-state-implementing.png`、`nlc-state-pending.png` |
| M3-12 | `/states/` 州目录仅在表格后提供单一护理行次级入口，不每行重复，不假设访问即居住 | 🟢 通过 | P03、`test_m3.test_08`、`test_m3.test_06` |
| M3-13 | 51 个州综合页在概览之后提供折叠 `<details>` 入口；默认折叠、展开可用、移动/键盘可读；不混同 NLC 状态 | 🟢 通过 | P04、`test_m3.test_08`、`state-profile.png`、`mobile-state-profile.png` |
| M3-14 | 加州 RN 指南保留原路径、原内容与 `$39` 路径，增加 NLC 规则/查询器/远程 RN 比较/官方来源/最终确认，不改实质政策 | 🟢 通过 | P05、`test_m3.test_09`、`california-rn-guide.png` |
| M3-15 | 招聘页反向连接 NLC 政策、查询器、方法/数据、关联州官方规则；执照措辞与居住限制分开；同州不重复同一链接 | 🟢 通过 | J02、`test_m3.test_10`、`test_m3_js` R04–R06、`jobs-to-policy.png`、`jobs-landed-policy.png` |
| M3-16 | 招聘页返回时恢复搜索词/筛选/排序/滚动位置/已展开卡片；外部链接不泄露筛选与搜索信息 | 🟢 通过 | J03a–J03b、`MODE_external_links_no_filter_leak`、`test_m3_js` R01–R04、`jobs-return-restored.png` |
| M3-17 | 过期/关闭职位自动撤下；不得恢复过期内容或申请入口，可提示不可用；有效职位正常恢复 | 🟢 通过 | J04、J05、J06、`test_m3_js` R02–R03、`jobs-unavailable.png`、`jobs-expired-removed.png` |
| M3-18 | 方法页政策数据与招聘数据分离（来源、收录、执照措辞、居住限制、日期、申请链接、未知/冲突、限制 8 项） | 🟢 通过 | P06、`test_m3.test_11`、`method.png` |
| M3-19 | 数据集说明与 Dataset 结构化数据不混入招聘；招聘不入数量/Atom/数据集 | 🟢 通过 | P07、`test_m3.test_12`、`test_m3.test_03`、`M3-SEO-Diff` |
| M3-20 | Terms/Privacy 按实际实现披露独立研究、非监管/雇主、不保证资格/岗位、申请在雇主网站、第三方页面责任；Privacy 如实写筛选/搜索/URL/浏览器历史/sessionStorage/Cloudflare/外部跳转/邮件，不声称未收集任何数据 | 🟢 通过 | P08、`test_m3.test_12`、`test_m3.test_05` |
| M3-21 | Pricing `$39` 保持、`$19` 不展示不开放；三模式政策与价格主内容一致 | 🟢 通过 | P09、`test_m3.test_03`、`test_m3.test_13`、`pricing.png` |
| M3-22 | Title/Meta/Canonical/Robots/Sitemap(374)/JSON-LD/Breadcrumb 与基线一致；招聘页 `noindex,follow` 不入 sitemap；全站无 JobPosting；不新增 SEO 页/不批量刷新 lastmod | 🟢 通过 | `M3-SEO-Diff.md`、`test_m3.test_03`、`test_m3.test_04`、`test_m3.test_05` |
| M3-23 | `llms.txt` 分离招聘与政策数据；sample 不写成实时岗位，live 说明复核与撤下；off 不出现招聘段 | 🟢 通过 | `M3-SEO-Diff`、`test_m3.test_04`、`test_m3.test_01` |
| M3-24 | 三模式一致：所有模板/JS 动态链接/导航/页脚/上下文入口使用同一模式来源（`jobs_mode()`/`data-checker-jobs`/`data-jobs-mode`），off 无任何招聘资源 | 🟢 通过 | MODE_three_mode_consistency、MODE_live_jobs_38、`test_m3.test_02`、`test_m3.test_05`、`test_m3_js` C01 |
| M3-25 | 六视口 × 12 关键页无横向溢出 | 🟢 通过 | MODE overflow matrix、`test_m3.test_06`–`test_14`、`M3-Test-Results.json` |
| M3-26 | 真实浏览器完成四条用户旅程与异常/恢复场景；至少 15 张指定命名截图（实际 21 张） | 🟢 通过 | `tools/capture_m3.py`、`docs/M3/screenshots/`、`M3-User-Journeys.md`、`visual-review.html` |
| M3-27 | 全量回归 + 新增 M3 专项测试全部通过；11 类文档交付；本地提交、不推送、不合并 main、不部署生产；不改生产支付、不开放 `$19`/调度 | 🟢 通过 | `M3-Test-Results.json`、`M3-Verification-Manifest.json`、Git 状态/最终回报 |

### 4.1 逐项实测记录

- **M3-01** off 查询器结果无招聘配置/入口/脚本；compact/state/guide/method 无上下文；全站 0 个 `/jobs/` 链接；375 页/374 sitemap/14 feed
- **M3-02** TX→FL `yes` 仅在 NLC 显示；非 NLC `no`、同州 `same_state`、TX→CA `no`、TX→MA/MI `not-yet`、缺参/非法州均不显示
- **M3-03** 标题 `RN Job Examples`；正文含 `Historical research examples…not live openings`、`Examples checked December 18, 2026`；链接 `Compare example RN job requirements →`；DOM 顺序在 `.result-links` 之后；首页与 `/tools/checker/` 一致
- **M3-04** 结果区禁用文案命中 0；每次渲染最多 1 个 `.result-jobs`；note 明示 compact 是执照规则、非雇主录用决定
- **M3-05** 所有不满足条件的结果 `resultJobCount=0` 且 `data-jobs-context=""`；重置/切换后旧入口立即消失
- **M3-06** 检查器 → 招聘页 → 后退（入口恢复）→ 前进 → 后退 → 刷新，五次均恢复 `yes + sample` 与入口
- **M3-07** Reset 后三下拉为空、结果隐藏、`data-result-type=idle`、`location.search=""`、入口 0；390×844 截图无溢出
- **M3-08** live 成功 `data-jobs-context=live`；503 → `unavailable`、无 `.result-jobs`、`yes` 结论仍在；10s 超时（实测 9.76s 触发）后 `unavailable` 且晚到负载不追加；挂起 4s 的响应在 Reset 后被丢弃
- **M3-09** `#rn-job-requirements` 在 `.cta-band` 之后；含 `Comparing remote RN roles?`、雇主条件说明与 `Compare example RN job requirements →`、`How job listings are checked`
- **M3-10** imlc / psypact / counseling / social-work / pt-compact / telemedicine 页面 `jobsContexts` 为空且 `main a[href^="/jobs/"]` 为 0
- **M3-11** 四态各 1 个 `p.detail-context-jobs`，状态 lead 与禁止矛盾词检查通过；`noteTop ≥ detail-layout.bottom`；51 页静态断言通过
- **M3-12** 1 个 `[data-jobs-context="states-index"]`，位于 `main table` 之后；区块内 1 个 `/jobs/remote-rn/` 链接；文案含 `Nursing roles:` 与 `separate from compact status data`
- **M3-13** 1 个 `details.state-jobs-details`，默认 `open=false`，位于 `.state-summary-grid` 之后；summary 为 `Remote RN roles and Texas compact status`；桌面与 390×844 展开截图通过
- **M3-14** `#after-california-license` 在 `#scope` 之后、CTA 之前；双栏含 `/compacts/nlc/`、`/compacts/nlc/california/`、`/tools/checker/?compact=nlc`、`/jobs/remote-rn/` 与 `$39 Playbook covers license steps, not employer hiring decisions.`；`$39` 在、`$19` 无
- **M3-15** NICU 卡片 Next steps 含 `/compacts/nlc/`、`/tools/checker/?compact=nlc`、`/method/#jobs-data`、`/states/texas/`（`Read Texas licensing rules (license wording)`）；Magellan 卡片同州仅 1 个 `/states/louisiana/` 链接（4 链接，去重后）；含执照与居住分开说明
- **M3-16** `/jobs/remote-rn/?license=accepted&sort=posted` + 展开 `rn-detail-centene-1676761` + 滚动 1557px → 点击 Texas 州规则 → 后退：URL/checkbox(`license:accepted`)/sort(`posted`)/展开卡片(同一 id)全部恢复，滚动偏差 0px；外部 `data-external` 链接不含 `q/license/sort/residence` 查询参数
- **M3-17** live 503 → `We couldn't refresh these listings.`、0 卡片、0 申请入口；expiry 夹具 13.58s 后 38 条自动撤下 → `No recently verified openings.`、0 卡片/0 详情/0 `.data-external`；向 sessionStorage 写入已失效详情 id 后刷新仍 0 卡片 0 详情 0 申请入口
- **M3-18** `#jobs-data` 8 个 li；含 `Remote RN job listings are a separate data type`、`Policy counts…cover state-compact policy records only`、`Employment listings are not counted as policy records…`
- **M3-19** `/dataset/` 含 `The open dataset covers state-compact policy records and verified state board records only.` 与 `separate type of employment research…not included in the CC BY 4.0 state-compact compilation`；Dataset JSON-LD 不含招聘字段；62 项数据导出字节与基线一致
- **M3-20** Terms 新增 `Remote RN job listings` H3；Privacy 新增 `Job listing search and browser storage` H3，含 `compact-rn-jobs-view`、`/api/jobs/remote-rn`、sample 历史样例句、Cloudflare 段；未出现 `we collect no personal data` 类否认句
- **M3-21** sample `/pricing/` 有 `$39`、无 `$19`；三模式 `main_body` 与政策导出/feed/sitemap/静态资源哈希一致（测试断言通过）
- **M3-22** 对比 6fba9da：三模式 Title/Description/Canonical/Robots/JSON-LD 变更均为 0；sitemap 字节一致 374 行；feed 字节一致 14 条；jobs 页 canonical 自指、robots `noindex,follow`、不在 sitemap；全站 `JobPosting` 0
- **M3-23** sample/live 各追加 4 行 `## Remote RN job listings (separate from policy data)`，off 无差异；sample 行含 `dated historical research examples…not live openings`；live 行含 `re-checked against the employer's posting…removed when expired or closed`
- **M3-24** off：compact/home/state 无招聘区块与 0 链接；sample：入口标签 `Compare example RN job requirements`、首页 `#rn-examples[data-jobs-mode=sample]`；live：`Compare remote RN job requirements`、首页 `data-jobs-mode=live`、招聘页 38 条真实岗位；`checker.js` 从 `[data-checker-jobs]` JSON 单一来源读取模式
- **M3-25** 1440×900 / 1280×800 / 768×1024 / 390×844 / 360×800 / 320×700 × 12 页 = 72 格，溢出格 0，最大 `docScrollWidth-innerWidth = 0px`
- **M3-26** 51/51 浏览器检查通过，耗时 124.9s；21 张真实 headless Chrome 截图（含 15 张指定命名 + 6 张补充）；`visual-review.html` 内嵌全部截图与流程
- **M3-27** 17 条命令全部 EXIT=0；M3 新增专项测试 15 Python + 19 JS = 34 项通过；生产 `data/site.json jobs.mode=off` 未改；仅本地提交 `feature/v2-policy-jobs-integration`，未推送/未合并/未部署

## 5. 真实浏览器验收摘要

- 脚本：`tools/capture_m3.py`（headless Chrome via CDP，端口 9345；本地服务器 `tools/serve_m13` 同源 API）
- 时间：2026-12-18T12:54:24Z，耗时 124.9s；通过 **51/51**，失败 0
- 检查分组：sample checker C01–C04；off C07；live C08–C11；sample jobs J01–J03；policy pages P01–P10；三模式 MODE；live 失败/过期 J04–J06；溢出矩阵 72 格
- 视口：1440×900、1280×800、768×1024、390×844、360×800、320×700；72 格横向溢出 **0**，最大差值 **0px**
- 截图：21 张（15 张指定命名 + `checker-live-result.png`、`checker-live-unavailable.png`、`nlc-state-implementing.png`、`nlc-state-pending.png`、`jobs-expired-removed.png`、`jobs-landed-policy.png`）
- 夹具（仅本地验收，不改生产）：16s TTL 过期数据副本；首请求延迟 4s 的正常数据服务；首请求挂起 12s 的超时服务（页面超时 10s）；503 `status=unavailable` 服务

## 6. 自动化回归摘要

| 命令 | 退出码 | 计数 | 结果 |
|---|---|---|---|
| `python -B -X utf8 tools/test_data_gates.py` | 0 | 14 tests | 14/14 OK |
| `python -B -X utf8 tools/test_gates.py` | 0 | 31 tests | 31/31 OK |
| `python -B -X utf8 tools/test_playbook_gates.py` | 0 | 7 tests | 7/7 OK |
| `python -B -X utf8 tools/test_release_gates.py` | 0 | 6 tests | 6/6 OK |
| `python -B -X utf8 -m unittest tools.test_m1_homepage -v` | 0 | 28 tests | 28/28 OK |
| `python -B -X utf8 -m unittest tools.test_m13 -v` | 0 | 22 tests | 22/22 OK |
| `python -B -X utf8 -m unittest tools.test_m2 -v` | 0 | 22 tests | 22/22 OK |
| `python -B -X utf8 -m unittest discover -s tools/jobs/tests -t .` | 0 | 147 tests | 147/147 OK |
| `python -B -X utf8 -m unittest tools.test_m3 -v` | 0 | 15 tests | 15/15 OK |
| `node tools/jobs/tests/js_harness.js` | 0 | 17 tests | 17/17 passed |
| `node tools/test_m13_home_js.js` | 0 | 18 tests | 18/18 passed |
| `node tools/test_m2_jobs_js.js` | 0 | 34 tests | 34/34 passed |
| `node tools/test_m2_timeout_js.js` | 0 | 13 tests | 13/13 passed |
| `node tools/test_m3_js.js` | 0 | 19 tests | 19/19 passed |
| `node tools/checker_regression.js site/static/checker.js .tmp/m3-preview/off/assets/data/checker.json .tmp/m3-logs/checker-regression.json current` | 0 | 15606 combinations | {'combinations': 15606, 'same_state': 306, 'cross_state': 15300, 'compacts': 6, 'states': 51} |
| `python -B -X utf8 site/build.py` | 0 | 375 HTML pages | 375 HTML / 374 sitemap URLs / 14 feed entries |
| `python -B -X utf8 tools/check_links.py` | 0 | 1 audit | PASS (dead internal 0, missing assets 0, invalid anchors 0, disallowed external 0, sitemap errors 0) |

- 全部 17 条命令 EXIT=0；新增 M3 专项测试 **34 项**（`test_m3.py` 15 + `test_m3_js.js` 19）全部通过
- checker 回归：{"combinations": 15606, "same_state": 306, "cross_state": 15300, "compacts": 6, "states": 51}；`failure_counts={}`
- 完整原始日志在 `.tmp/m3-logs/`（不入库），结构化结果见 `M3-Test-Results.json`

## 7. 未测项与边界说明

- 🟡 真实设备（iOS Safari / Android Chrome）与屏幕阅读器人工测试未执行；移动端以 headless Chrome CDP 视口仿真 + 触摸模拟 + 溢出/折叠实测为准，真机留待独立验收或 M4.2 预发布实测。
- 🟡 独立验收尚未进行；本文件只陈述开发方自测证据，不自行标记 M3 通过，不修改 Tracker 勾选状态。
- 🟡 生产 `jobs.mode` 保持 `off`；M3 分支未推送、未合并 main、未部署生产；`$19` 未开放；生产调度未启用。
- 说明：基线对比中 off 模式 HTML 有 365 页仅多一个空行、2 页（首页/查询器）多一个 Reset 按钮，无任何招聘入口或政策内容变化；sample/live 实质内容变化仅限 111 个预期的上下文页面（见 `M3-SEO-Diff.md`）。

## 8. M3 独立验收遗留整改（M4 前最终整改记录，取代早期实现描述）

> 本节记录 M3 分支最终推送前完成的三项整改；与上文早期描述冲突处以本节为准（尤其：不再存在单引号 href 绕过，招聘上下文不再仅限 `yes`）。回归证据在 `.tmp/m4-logs/m3-final/`（不入库），摘要见 `docs/M4/M4-QA.md` 与 `docs/M4/M4-Test-Results.json`。

### 8.1 招聘接口可信度（P0）
- 共享核验核心 `site/static/jobs/jobs-validity.js` 新增 `isHttpsUrl`、`jobTrusted`、`validPublicJobs`、`evaluatePayload`、`MAX_CLOCK_SKEW_MS`（5 分钟时钟偏移）；`evaluatePayload(payload, now, ttlMs)` 返回 `{usable, reason, status, validCount}`。
- 严格要求：payload 为对象；`status` 仅 `ok`/`empty`（`degraded`/`unavailable`/未知显式拒绝）；`jobs` 为数组；`total === jobs.length`；`employer_count` 合法；`generated_at` 必填、可解析、不晚于 `now+5min`、不早于 `now-ttl`（48h）；`status=empty` 时 `jobs` 必须为空；每岗位满足 `jobTrusted`（`employer_id`、`fully_remote`、`https` 的 `canonical_url`/`apply_url`、`last_verified_at`/`valid_until` 可解析、`last_verified_at <= now+5min`、`valid_until > last_verified_at`、当前未过期）；最终必须至少 1 个有效岗位且总数一致。
- 消费方统一：`checker.js` 的 `jobsPayloadTrusted`/`jobsAvailable`、`home-jobs.js` 的 `payloadTrust`/`pickJobs`/`fetchJobs`、`remote-rn.js` 的 `validJobs`/`fetchJobs` 全部走 `evaluatePayload`；`build.py` `render_shell` 保证 `jobs-validity.js` 先于 `checker.js` 输出。
- 不可信/失败/超时/迟到响应：清除动态招聘入口或保持 `unavailable`，保留原执照结论与政策链接、查询器可用、无无限 loading；`status=empty` 合法零供给不暗示在招岗位。
- `tools/test_m3_js.js` 新增/覆盖：C04–C17（含 21 类 payload 信任矩阵、12 种不可信条件防回退、迟到响应不覆盖、缺核心 fail-closed、源码合同）。

### 8.2 NLC 不同结果的业务路径（P0/P1）
- `canShowJobsContext` 从“仅 `yes`”放宽为 NLC 跨州 `yes` / `no` / `not-yet`，同州、非 NLC、off、缺配置继续不展示。
- `jobsContextContent` 按 `sample`/`live` × `yes`/`no`/`not-yet` 输出中性文案：
  - sample 明示 `Historical research examples from official employer postings, not live openings` 与样本日期；`yes` 标签 `Compare example RN job requirements`，`no`/`not-yet` 明示示例视图不改变上方结论；
  - live：`yes` 提示 `Compare remote RN job requirements`（雇主可附加执照/居住/排班条件）；`no` 提供 `Check whether employers require a separate state license`；`not-yet` 提供 `Research employer license and schedule requirements`；均说明不暗示额外执业权限或录用；
  - 全量禁用资格/录用/合法工作类表述，`data-jobs-kind` 标注结果类型，`data-jobs-context` 标注 `sample`/`live`/`pending`/`unavailable`。
- `tools/test_m3_js.js` C01–C03、C05–C08、C11–C14、C17 覆盖三结果、同州/非 NLC/off 拒绝、模式文案与迟到响应隔离。

### 8.3 回归测试检查盲区（P0）
- `tools/checker_regression.js` 重写为结构化 HTML 解析（`parseAnchors`/`parseAttrs` 支持双引号、单引号、无引号与任意属性顺序），分别校验：政策链接块（数量/顺序/href/标签与 `result.links` 完全一致）、招聘入口块（数量 0/1、`data-jobs-kind`、唯一 anchor、href 固定 `/jobs/remote-rn/`、标签按模式×结果类型、禁用文案、sample/live 区分、不得与政策链接重复）、全页 anchor 总数与容器 `data-jobs-context` 属性。
- 三模式全量矩阵 15,606 组：`off`（无配置，0 入口）、`sample`（期望 2,550 个 NLC 跨州入口）、`live` × 16 个 API 状态（`valid`/`partial_valid`/`jobs_empty_object`/`all_expired`/`missing_fields`/`status_empty`/`status_degraded`/`status_unavailable`/`unknown_status`/`generated_future`/`generated_stale`/`future_verified`/`http_503`/`invalid_apply_url`/`bad_total`/`empty_with_jobs`）；每个用例异步 `settle()` 后断言，防陈旧响应串扰。
- M0 基线逐项比较：`tools/make_checker_baseline.js` 从 `.tmp/v2/M0/checker/matrix-15606.jsonl` 生成 `tools/baseline/checker-m0-policy-baseline.tsv`（15,606 行，SHA256 `e7b42ea8e138d338c462359699c3fa3624048057300797f1b6fc768f144a1b85`）；`M4-Checker-Regression.json` 记录结论/文本/原链接差异均为 0、非预期变化为 0。
- 三模式构建验证：`test_gates` 31/31、`test_m3` 15/15、`checker_regression` 通过（`failure_counts={}`）。

### 8.4 M3 最终回归（整改后）
- 17 条回归命令全部 EXIT=0：`test_data_gates`、`test_gates`、`test_playbook_gates`、`test_release_gates`、`test_m1_homepage`、`test_m13`、`test_m2`、`tools/jobs/tests`、`js_harness`、`test_m13_home_js`、`test_m2_jobs_js`、`test_m2_timeout_js`、`test_m3`、`test_m3_js`（23/23）、`checker_regression`（15,606 组/三模式/16 live 状态/M0 基线零差异）、`site/build.py`（off 375 HTML/374 sitemap）、`check_links`（PASS）。
- 期间仅本地提交并推送 `feature/v2-policy-jobs-integration`；不改 `data/site.json`（保持 `jobs.mode=off`）、不部署生产、不合并 main。
