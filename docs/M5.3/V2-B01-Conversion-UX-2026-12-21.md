# V2-B01：站内转化与体验精修

- 日期：2026-12-21
- 分支：`feature/v2-b01-conversion-ux`（基线 `main == origin/main == 15b8075f6ff748e401af54cb55bf711035df09d2`；仅本地提交，未 push、未建 PR、未合并 main、未部署）
- 状态：待总指挥独立工程验收
- A21：**WAIVED / NOT TESTED (owner decision 2026-12-19)**（未改写为 PASS）

## 1. 范围与边界

允许修改的文件（全部落在本地提交）：

| 文件 | 变更 |
| --- | --- |
| `site/build.py` | B01-1 `/pricing/` 25 行透明路线表 + 三内链 + 计数口径说明；B01-2 首页 `.home-rn-entry` 独立 grid-area；B01-3 checker 表单 NLC 标签/提示/澄清控件与 `/tools/checker/` 使用说明；B01-4 `/jobs/remote-rn/` 快捷筛选容器、对比栏/状态/面板容器与 `terms_jobs_privacy` 补 “shortlisted comparison items” |
| `site/static/site.css` | 首页 hero grid（含 `has-rn` 与 900px/600px 断点）、pricing 路线表与注释、NLC 字段/结果提示、快捷筛选与对比栏/面板、移动端 600px 规则（含溢出修复 3 处） |
| `site/static/checker.js` | NLC 主州标签切换、`nlcLicenseNote()`、`renderResult()` 附加 `data-checker-nlc-license-note`、`syncNlcLicense()`、Reset/preset/深链复位；`buildResult` 未改 |
| `site/static/jobs/remote-rn.js` | 日期精度（`formatTimestampUtc`/`formatDatePrecision`/`formatDayShort`，`formatDay` 导出不变）；快捷筛选；本地对比（上限 3、提示、并排面板、会话视图复用 `compact-rn-jobs-view`）；无 `innerHTML` |
| `tools/jobs/tests/js_harness.js` | 保留既有 J01–J34，追加 J35–J39（39 cases） |
| `tools/test_m1_homepage.py` | 仅 359–363 行 Findly 页脚断言同步为纯文本外链 |
| `tools/test_v2_b01_conversion_ux.py` | 新增，7 tests |
| `.github/workflows/pr-ci.yml` | 仅追加 1 步 `V2-B01 conversion and UX checks`（20 → 21 steps；权限仍 `contents: read`；零密钥零部署） |
| `docs/M5.3/V2-B01-Conversion-UX-2026-12-21.md` | 本报告 |
| `docs/CompactIndex-V2-Tracker.md` | 追加 V2-B01 阶段记录 |

未触碰：`deploy.yml`、`functions/*`、`wrangler.toml`、`data/*.json`、`data/jobs/sources.json`、`data/jobs/store/*`、`data/jobs/published/*`、`tools/build_playbook_product.py`、`docs/M4.1/release-candidate/*`、`tools/test_m411.py`、`tools/baseline/checker-m0-policy-baseline.tsv`、`tools/test_gates.py`/`check_links.py`/`production_commerce_gate.py`/`test_release_gates.py`/`test_playbook_gates.py` 零修改；`_jobs_static_seo_sections` 未改；`/jobs/remote-rn/` 保持 `noindex, follow`、sitemap 仍 374；IndexNow 未动；未运行 `daily_sync_job`、未写 KV、未 SSH VPS、未改 `\CompactIndex\JobsDailySync`（仍 Disabled，`data/jobs/locks` 0 文件）；两个未跟踪文档 `docs/CompactIndex-Gemini-Handoff-2026-12-19.md`、`docs/CompactIndex-V2-Audit-2026-12-20.md` 及 `docs/youtube/`、`marketing/youtube-assets/` 原样未碰；临时产物全部在 `.tmp/v2-b01/`（gitignored，未入库）。

## 2. 实施要点

### 2.1 B01-1 `/pricing/` $39 Playbook 透明化（`site/build.py`）
- `PRICING_ROUTE_STATE_ORDER = ("CA","NY","FL","IL","MA")`（L4093）、`PRICING_ROUTE_TYPE_LABELS`（L4094：`endorsement`→`Endorsement route`、`single_state_application`→`State license application`）、`pricing_route_records()`（L4100）、`pricing_included_routes_html()`（L4111）——由 `ENDORSEMENTS` 自动生成，筛选 `state_code in ("CA","NY","FL","IL","MA")`、排除 `route_type == "independent_application_no_endorsement"`，按州序 CA→NY→FL→IL→MA 与 `compact_slug` 序；**非手抄**。
- 精确 25 行：CA 6 / NY 6 / MA 6 / IL 4 / FL 3；14 Endorsement route + 11 State license application。列：State、Compact / Profession、Route Type、State Board（站内 `/compacts/{slug}/{state_slug}/`）、Documented Fee、Verified Date；纯 HTML 静态可读，移动端 `.table-scroll` 横向滚动（`table.data-table.included-routes-table { min-width: 880px; }`）。
- `page_pricing()`（L4134）：`section.section.section-rule#included-routes`（L4260）插在 `#supported-scope` 之后、`#free-checklist-sample` 之前，含 `table.included-routes-table`（L4272）、`.included-routes-notes`（L4278，澄清三组口径 **306** 条州-紧凑记录（`six-compacts-state-matrix.csv`）/ **26** 条州委员会记录（含 Texas Counseling、Texas BHEC 等无 endorsement 路径）/ **25** 条已核对州执照路线 = 14 endorsement + 11 state license application，并点明并非 25 份独立州申请指南，严禁 “25 verified endorsement routes” 式笼统表述）。
- 主卡片 `.price-action` 内 `{playbook_action}` 前新增 `.price-action-links`（L4349）：`#included-routes` "See the 25 included routes" · `#supported-scope` "Supported scope & exclusions" · `#free-checklist-sample` "Free checklist sample"；Creem `$39` 链接与既有文案不动。
- 不改 `tools/build_playbook_product.py` 与 `docs/M4.1/release-candidate/*` ZIP。

### 2.2 B01-2 首页移动端 390×844 首屏优化（`site/build.py` + `site.css`）
- `page_home()`（L1807）：`hero_grid_class = "wrap home-hero-grid has-rn" if mode != "off" else "wrap home-hero-grid"`（L1868）；`{rn_entry}` 移出 `.home-hero-meta`，成为 `.home-hero-grid` 的直系子块（`</div>{rn_entry}`，位于 `.home-hero-copy` 之后、`.home-checker` 之前）；`.home-hero-meta` 仅留 `home-trust` + `home-proof`。
- `site.css`：`.home-hero-grid`（L910）、`.home-hero-grid.has-rn` `grid-template-areas: "copy checker" "rn checker" "meta checker"`（L911）、`.home-rn-entry { grid-area: rn; … }`（L915–918）；`@media (max-width: 1100px)` 附近（L1103–1104）`"copy" "rn" "checker" "meta"`；`@media (max-width: 600px)`（L1127–1131）`.home-rn-entry { display:flex; align-items:center; min-height: 44px; }` 且隐藏说明 `<p>`。
- 桌面保持左栏 copy + RN 入口 + proof、右栏 checker；手机 RN 入口位于 H1/副标题下方、查询卡片上方；off 模式不输出 `.home-rn-entry` 无空白占位。
- `tools/test_m1_homepage.py:359-363` 同步为纯文本 Findly 断言（`href="https://findly.tools/compactindex"`、`rel="noopener">Findly</a>`、无 `findly-tools-badge` / `utm_source=compactindex` / `<img>`）。

### 2.3 B01-3 查询器 NLC 措辞与多州执照澄清（`site/build.py` + `checker.js`）
- 绝不改 `buildResult` 默认返回；15,606 回归 0 差异。
- `checker_form()`（L1606）：主州 `<label>` 加 `data-checker-home-label`（L1641，默认 “State where you hold a license”）；`data-checker-home-hint`（L1649）追加 “Under the NLC, your primary state of residence determines eligibility, and a single-state RN license is not the same as an NLC multistate license.”；新增 `.field.nlc-license-field[data-checker-nlc-license][hidden]`（L1650–1652）：问题 label “Do you hold an active NLC multistate license issued by your primary state of residence?”、`<select data-checker-nlc-license-select>`（无 `name`，不写默认 URL）三选项：`""` "Not sure / just checking compact rules"、`multistate` "Yes — active NLC multistate license"、`single_state` "No — single-state RN license only"；可选说明 “Optional. This does not change the compact result; it adds a note on single-state RN licenses and NLC multistate licenses.”。
- `site/static/checker.js`：`HOME_HINTS`（L28，`""` 与 `nlc` 末尾追加 NLC 主州与单州执照说明）；`nlcLicenseNote(compact, home, target, result, licenseValue)`（L558）；`renderResult()`（L584，L602–604 拼 `<div class="result-nlc-license" data-checker-nlc-license-note>`，位于 policy links 之后、`attachJobsContext` 之前）；`setupForm()`（L644）内 `syncHomeHint`（L656）、`syncNlcLicense(resetValue)`（L662：`compact.slug === "nlc"` 时 label 变 “Primary state of residence” 并显示字段，否则恢复并隐藏且清空值）、`syncCompactUi(resetNlc)`（L671）；compact change handler 最终为两行 `if (sel === compactSel) syncHomeHint();` / `if (sel === compactSel) syncNlcLicense(false);`（L743，保留 `test_m13.py` `test_05` 断言的字符串形式）；preset/Reset/`applyLocation()` 调 `syncCompactUi(true)`；`run()` 仅在 `compact.slug === "nlc"` 时传 `nlcSel.value`；`nlcSel` change 仅在 touched 后重跑。切非 NLC / Reset 隐藏并清空为 `""`；全程 `location.search` 不出现 nlc 参数。
- `page_checker()` “How to use this checker” 第 2 步（`site/build.py:3579` 函数内）补 NLC 提醒：“…For the NLC, choose your primary state of residence; a single-state RN license is not the same as an NLC multistate license.”。

### 2.4 B01-4 `/jobs/remote-rn/` 交互升级（`site/build.py` + `remote-rn.js` + `site.css`）
- 标记：`page_remote_rn()`（L1249）在 `.jobs-toolbar` 后、`jobs-filters` 前插入 `[data-jobs-quick-filters][role=group][aria-label="Quick filters"]`（L1349）；`terms_jobs_privacy` 的存储视图清单补 “shortlisted comparison items”。
- `remote-rn.js` 日期精度：`formatTimestampUtc(iso)`（L264：`Dec 21, 2026 · 01:48 UTC`）、`formatDatePrecision(iso)`（L248，仅日期回退天级或 “Not stated”）、`formatDayShort(iso)`（L257）；`formatDay()` 原导出与行为不变。卡片显示 “Posted Dec 7, 2026” 与 “Verified Dec 20, 2026 · 10:28 UTC” / “Research example · checked … UTC”；详情区分 “Posted” / “Last verified … UTC” / “Valid until … UTC”；sample 不显示 posted。
- 快捷筛选（`buildQuickFilters` L1479、`syncQuickFilters` L1509、`quickFilterSpec` L278、`quickStateOptions` L293）：位于 `.jobs-toolbar` 下方、`.jobs-list` 上方；`is-empty-supply` 与 `.no-js` 隐藏；高频按钮 Compact accepted / Compact required / No weekends / Case management / Utilization review / Telephone triage 及快捷 Live in state 选择（`select[data-quick-state]`），**仅渲染当前供给有数据项**；`aria-pressed`；与复选框/chips/Clear all/URL 双向同步；移动端单行容器内横滚（`flex-wrap: nowrap; overflow-x: auto`）不推下首条岗位。
- 本地对比（`cleanCompareList` L131、`cleanCompareIds(ids, validJobs)` L139、`toggleCompareId` L150、`compareSummary` L304、`buildCompareTable` L1580、`renderCompare` L1633、`applyStoredCompare` L1682）：最多 3 条，无账号、无新网络请求、无新 storage key；过期/无效项自动剔除；卡片脚部 “Compare”/“In compare” 按钮 `data-job-compare`/`aria-pressed`；第 4 条拒绝并经 `role="status" aria-live="polite"` `data-jobs-compare-status` 提示 “Compare up to 3 roles. Remove one to add another.”；选中 ≥1 显示 `[data-jobs-compare-bar]`（计数 “Compare (2/3)”、各已选简称 + 单独移除按钮、“Compare side by side”（≥2 可展开，1 条提示再选 1 条）、“Clear compare”）；展开 `[data-jobs-compare-panel]` 并排 2–3 条，10 行：Employer & Job ID、Role category、License requirement（Compact preferred 独立标注）、Residency、Work time zone & schedule、Weekends、Experience、Pay、Posted date & last verified (UTC)、Official posting（仅 live；sample 无外链）；纯 `createElement`/`textContent`，全程无 `innerHTML`。
- 持久化：`buildStoredView(search, scrollY, at, expandedIds, q, compareIds)` 第 6 参可选默认 `[]`（L172）；`sanitizeStoredView`（L187）校验 `compare` 数组、单 ID `/^[A-Za-z0-9_-]{1,160}$/`、去重截断 ≤3；仍复用唯一键 `compact-rn-jobs-view`；不新增 storage key/cookie/URL 对比 ID/新请求；`renderAll`（L2011）与 `saveView`（L2172）接入；`buildCard`（L1915）/`buildDetail`（L1718）与事件委托（L2419–2421）。

### 2.5 测试与 PR CI
- `tools/test_v2_b01_conversion_ux.py`（7 tests）：`test_b01_1_included_routes_table_matches_source_data`、`test_b01_1_purchase_links_precede_action_and_creem_link_intact`、`test_b01_2_home_hero_rn_entry_position_and_styles`、`test_b01_3_checker_form_controls_and_static_copy`、`test_b01_3_checker_js_nlc_note_behaviour`、`test_b01_4_jobs_markup_quick_filters_compare_and_terms`、`test_b01_4_jobs_js_behaviour_dates_quick_compare_and_storage`。
- `tools/jobs/tests/js_harness.js` 追加 J35–J39：日期精度与 UTC 分钟/天级回退、快捷筛选仅渲染供给存在项、对比上限 3 与提示/过期移除、`compare` 存储往返与旧视图兼容、对比摘要字段完整性（含 preferred 独立标注）。
- `.github/workflows/pr-ci.yml`：在 “V2-A02 privacy and funnel checks” 后追加 `V2-B01 conversion and UX checks`（L65–66，`python -B -X utf8 tools/test_v2_b01_conversion_ux.py`）；21 steps，PyYAML 校验通过，权限未改。

## 3. 全量单测（严格串行，全部 exit 0）

| 套件 | 结果 |
| --- | --- |
| `python -B -X utf8 tools/test_v2_b01_conversion_ux.py` | **7 tests OK** |
| `node tools/jobs/tests/js_harness.js` | **39/39**（`all_passed: true`，J01–J39，日志 `.tmp/v2-b01/js_harness.log`） |
| `python -B -X utf8 -m unittest discover -s tools/jobs/tests -t .` | **212 tests OK**（34.942s，日志 `.tmp/v2-b01/jobs_unittest.log`） |
| `node tools/jobs/tests/test_m52_function.js` | **18/18**（`all_passed: true`，日志 `.tmp/v2-b01/m52_fn.log`） |
| `node tools/checker_regression.js site/static/checker.js site/dist/assets/data/checker.json .tmp/v2-b01-checker-regression.json current` | **pass: true**：`combinations 15606`、`same_state 306`、`cross_state 15300`、`yes 6522 / no 4504 / not_yet 4274`、`failure_counts {}`、baseline `policy_type_diffs 0 / policy_text_diffs 0 / original_link_diffs 0 / unexpected_changes 0 / conclusion_diffs 0`、`jobs_mismatches 0`（日志 `.tmp/v2-b01/checker_reg.log`） |
| `python -B -X utf8 tools/test_data_gates.py --ci` | **14 tests OK** |
| `python -B -X utf8 tools/test_playbook_gates.py` | **OK** |
| `python -B -X utf8 tools/test_release_gates.py` | **OK** |
| `python -B -X utf8 tools/test_m53_jobs_seo_prep.py` | **6 tests OK** |
| `python -B -X utf8 tools/test_v2_a01_thanks_pricing.py` | **4 tests OK** |
| `python -B -X utf8 tools/test_v2_a02_privacy_funnel.py` | **5 tests OK** |

注：未运行 `tools/jobs/tests/run_all.py`（会覆写 `docs/jobs/M5.1.1-Test-Results.json`）。

## 4. 三模式门禁（严格串行，PowerShell，环境变量对齐 `deploy.yml`，全部 exit 0）

| 模式 | 步骤 | 结果 |
| --- | --- | --- |
| `off` | 4 步 | build HTML **376**、sitemap **374**；`production_commerce_gate.py site/dist` PASS（`jobs.mode=off`，`html_files=376, playbook_links=26`）；`test_gates.py` **32 tests OK**；`check_links.py` PASS（Dead internal 0） |
| `sample` | 4 步 | build HTML **377**；commerce PASS（`jobs.mode=sample`）；`test_gates.py` **32 tests OK**；`check_links.py` PASS |
| `live` | 4 步 + 专项 | build HTML **377**；commerce PASS（`jobs.mode=live`）；`test_gates.py` **32 tests OK**；`check_links.py` PASS；`test_release_gates.py` OK、`test_playbook_gates.py` OK |

最终 `site/dist` 为最新 **live** 构建；sitemap 374；`/jobs/remote-rn/` 保持 `noindex, follow` 且不在 sitemap；未放宽任何门禁断言。

## 5. 真实 Chrome CDP 实测

环境：Chrome（`C:/Program Files/Google/Chrome/Application/chrome.exe`，`--headless=new` + CDP，Node 22），只读本地 HTTP 服务 `127.0.0.1:<随机>`；脚本 `.tmp/v2-b01/cdp_b01.js`（结果 `.tmp/v2-b01/cdp-results.json`，日志 `.tmp/v2-b01/cdp-run.log`）；live API 映射 `data/jobs/published/remote-rn.json`（43 条 → 有效 41 卡），`/__funnel/*` 返回 204；截图 16 张在 `.tmp/v2-b01/screenshots/`。最终一轮：`EXIT=0`、`runtimeExceptions 0`、`logErrors 0`、`requestHosts` 仅本地 `127.0.0.1:<port>` 与 `""`（无外域）。

### 5.1 首页 6 视口 × 3 模式（off / sample / live）

- 零横向溢出全部 True：360×800、320×700、768×1024、1280×800、1440×900、390×844 全部 `scrollWidth <= innerWidth`；320 视口三模式最终 `innerWidth 320, clientWidth 320, scrollWidth 320, wide: []`。
- 390×844 首屏：

| 模式 | hero class | RN 入口 | H1 底 | RN 入口 top/bottom（高） | 首查询选择框 top/bottom（高） | 主按钮 top/bottom（高） | 文案 / href |
| --- | --- | --- | --- | --- | --- | --- | --- |
| sample | `wrap home-hero-grid has-rn` | 有，`display:flex` | 166.8 | 230.3 / 274.3（44px） | 346.8 / 392.8（46px） | 617 / **665**（48px）≤ 844 | “Compare example RN job requirements →” / `/jobs/remote-rn/` |
| live | `wrap home-hero-grid has-rn` | 有，`display:flex` | 166.8 | 230.3 / 274.3（44px） | 346.8 / 392.8（46px） | 617 / **665**（48px）≤ 844 | “Explore remote RN jobs →” / `/jobs/remote-rn/` |
| off | `wrap home-hero-grid` | 无 `.home-rn-entry` | — | — | — / 336.8 | — / **609** | — |

- 桌面 1440×900（live）：RN 入口 left 112.5–638.7 / top 374.4–430.8；checker left 694.7–1312.5 / top 147–630.8（左栏 copy+RN+proof、右栏 checker 结构保持）。

### 5.2 `/pricing/` 透明路线表

| 检查项 | 实测 |
| --- | --- |
| 表格行数 | **25**：CA 6 / NY 6 / FL 3 / IL 4 / MA 6（顺序 CA→NY→FL→IL→MA） |
| Route Type 分布 | Endorsement route 14 / State license application 11 / other 0；标签仅 `["State license application", "Endorsement route"]` |
| 主卡片内链 | `["#included-routes","#supported-scope","#free-checklist-sample"]`，`linksBeforeCreem true` |
| Creem 链接 | `https://creem.io/product/prod_5NCAGEFewuqcDvPIQoaggp`，文案 “Get the Playbook — $39 ↗” |
| 计数口径 | 306 / 26 / 25 / 14 / 11 全部命中；`banned25Endorsement false`；`Checkout and billing:` 1 次、`Billing:` 1 次 |
| 桌面 1440×900 | `scrollWidth 1425 ≤ 1440`；点击首内链后 hash `#included-routes`，该 section 顶到视口顶（`secTop 0`，`scrollY 2850`） |
| 移动 390 | 25 行；`tableScrollClient 330 / tableScrollWidth 880 / overflowX auto`；整页 `scrollWidth 390` |

### 5.3 `/tools/checker/` NLC 措辞与澄清

| 步骤 | 主州 label | NLC 字段 | 结果 type / verdict | NLC note | `location.search` |
| --- | --- | --- | --- | --- | --- |
| 初始 | “State where you hold a license” | hidden，值 `""` | — | 无 | `""` |
| 选 `nlc` | “Primary state of residence” | 可见（`display:grid`），值 `""`；hint 含 NLC 说明 | — | 无 | `""` |
| 选 TX→FL 提交 | “Primary state of residence” | 可见，值 `""` | `yes` / “A compact pathway may be available from Texas to Florida.” | 无 | `""` |
| 选 `single_state` | 同上 | 值 `single_state` | `yes`，verdict 不变 | 有；位于 `.result-jobs` 之前（`noteBeforeJobs true`），`jobsContext true / jobsContextMode "live"`；文案含 “A single-state RN license does not authorize multistate practice under the NLC. Your primary state of residence, Texas, is an active NLC state: first confirm with the Texas board of nursing whether you can upgrade to an NLC multistate licens…” | `""` |
| 选 `multistate` | 同上 | 值 `multistate` | `yes` | 有；文案 “An NLC multistate license is issued through your primary state of residence. Confirm that your multistate license is still active and unencumbered, and that your primary state of residence has not move…” | `""` |
| 切 `psypact` | 恢复 “State where you hold a license” | hidden，值 `""` | — | 无 | `""` |
| 切回 `nlc` | “Primary state of residence” | 可见，值 `""` | — | 无 | `""` |
| 点 Reset | 恢复 | hidden，值 `""`；result 隐藏 | — | 无 | `""` |
| 点 preset `tx-ca-nursing` | “Primary state of residence” | 可见，值 `""`（compact nlc / home TX / target CA） | `no` | 无 | 不变 |
| 再选 `single_state` | 同上 | 值 `single_state` | 仍 `no` | 有；“A single-state RN license authorizes practice only in the state that issued it. Follow the official California requirements shown in the result above before practicing there.” | 不变 |
| 深链 `?compact=nlc&home=TX&target=FL` | “Primary state of residence” | 可见，值 `""` | `yes` | 无 | 保持 `?compact=nlc&home=TX&target=FL`（无 `nlc` 参数） |
| 移动 390×844（单州有 note） | — | — | — | `hasNote true` | `innerWidth 390, scrollWidth 390` |

全程 `location.search` 未出现 nlc 参数。

### 5.4 `/jobs/remote-rn/` live（41 卡）

| 检查项 | 实测 |
| --- | --- |
| 初始 | 41 卡；具体日期：首卡 `Posted Dec 7, 2026`、`Verified Dec 20, 2026 · 10:28 UTC`，样本 `['Posted Dec 7, 2026','Posted Dec 11, 2026','Posted Dec 18, 2026']`；`compareBtns 41`；bar/panel/status 均 hidden；`storageKeys {local:[], session:[], cookie:""}` |
| 快捷筛选按钮 | 6 个：`license:accepted` Compact accepted、`license:required` Compact required、`weekend:no_weekends` No weekends、`role:case_management` Case management、`role:utilization_review` Utilization review、`role:telephone_triage` Telephone triage；初始 `aria-pressed false`、`visible true`；`quickStateOptions` 46 项（`""` + 45 州，首项 `AL`） |
| 快捷↔复选框↔URL | 点 `license:accepted` → pressed true、复选框 checked、`?license=accepted`、21 卡、chip “1 active filter: Compact accepted”；再点 → 复位、`""`、41 卡；点复选框 → 同上 21 卡；选快捷州 `AL` → `?license=accepted&state=AL`、4 卡；Clear all → `""`、41 卡、quick pressed false、quickState `""`；`requestsDuringQuick 0` |
| 详情日期区分 | 点首卡展开 `hidden false`，详情含 Last verified / UTC / Valid until / “Posted Dec 7, 2026” / `Mmm d, yyyy · HH:MM UTC` 时间戳 |
| 对比上限 | 连点 3 卡 → bar 显示 “Compare (3/3)”、3 chips、panel 未展开、3 个 pressed；点第 4 卡 → 仍 “Compare (3/3)”、第 4 按钮 `aria-pressed false` 文案 “Compare”、状态 `role="status" aria-live="polite"` 显示 “Compare up to 3 roles. Remove one to add another.” |
| 并排面板 | 点 “Compare side by side” → `aria-expanded true`、3 列、10 行 `Employer & Job ID / Role category / License requirement / Residency / Work time zone & schedule / Weekends / Experience / Pay / Posted date & last verified (UTC) / Official posting`、3 条官方外链、`scrollClient 1198 == scrollWidth 1198`；单条移除 → “Compare (2/3)”、2 列且保持展开；Clear compare → bar/panel 隐藏、pressed 0；`requestsDuringCompare 0` |
| 持久化 | 选 2 条对比 + 首卡展开 + 搜索框输入 `case` → URL 仍 `""`（`qInUrl false`）、9 卡、“Compare (2/3)”、panel 展开；`sessionStorage['compact-rn-jobs-view'] = {search:"", scrollY:2398, at:…, expanded:["rn-detail-sedgwick-R81335"], q:"case", compare:["rn-detail-sedgwick-R81335","rn-detail-sedgwick-R81484"]}`；`storageKeys {local:[], session:['compact-rn-jobs-view'], cookie:""}` |
| 刷新恢复 | 刷新后 `search ""`、搜索框 “case”、9 卡、“Compare (2/3)”、仅当前过滤结果中可见的 1 张卡 pressed、panel 收起；清空搜索后 41 卡、“Compare (2/3)”、pressed 2 |
| 过期/脏 ID 清洗 | 手写 `rn-detail-fake-999` 到存储后刷新 → bar 仍 “Compare (2/3)”，存储 `compare` 被清洗回两个有效 ID |
| 移动 390×844 | `innerWidth 390, scrollWidth 390`；quick `clientWidth 366 / scrollWidth 975 / height 42 / top 498`、`flex-wrap nowrap`、`overflow-x auto`，首卡 `top 548`；选 2 条展开 → `docScrollWidth 390`、`body 390`、panel `overflowX hidden`、内部 `scroll client 364 / container scrollWidth 620`、`scrollXAfter 0`、`swImmediate 390`、`swAfterWait 390` |

### 5.5 `/jobs/remote-rn/` sample（3 卡）

- 3 卡；快捷筛选仅 3 个（`license:accepted`、`role:case_management`、`role:utilization_review`——sample 供给无 required/no_weekends，符合“仅渲染当前供给有数据项”）；快捷州 `["", "LA"]`。
- 首卡 tag “Research example · checked Dec 18, 2026 · 02:13 UTC”，`firstPosted ""`（sample 不显示 posted）；`apiRequestsSample 0`。
- 3 条全选 “Compare (3/3)”，面板 3 列、9 行（无 “Official posting”）、`externalAnchors 0`、`httpAnchors 0`。

### 5.6 截图清单（16 张，均在 `D:\codex\compact-index\.tmp\v2-b01\screenshots\`，gitignored 未入库）

| 文件 | 内容 |
| --- | --- |
| `home-sample-390x844.png` | 首页 sample 移动首屏（RN 入口在 H1 下、主按钮在首屏内） |
| `home-sample-1440x900.png` | 首页 sample 桌面 |
| `home-live-390x844.png` | 首页 live 移动首屏 |
| `home-live-1440x900.png` | 首页 live 桌面 |
| `home-off-390x844.png` | 首页 off 移动（无 RN 入口占位） |
| `home-off-1440x900.png` | 首页 off 桌面 |
| `pricing-desktop-1440x900-top.png` | `/pricing/` 桌面顶部（主卡片内链） |
| `pricing-desktop-included-routes.png` | `/pricing/#included-routes` 桌面（表 + 注释） |
| `pricing-table-desktop.png` | 25 行表桌面特写 |
| `pricing-mobile-table.png` | 390 移动端表横向滚动 |
| `checker-nlc-single-state-desktop.png` | 查询器 NLC + single_state 桌面（结果卡内 note） |
| `checker-nlc-single-state-mobile390.png` | 同场景移动 390 |
| `jobs-live-compare-desktop.png` | live 岗位页对比栏 + 并排面板桌面 |
| `jobs-live-mobile390.png` | live 岗位页移动（快捷筛选单行横滚） |
| `jobs-live-mobile390-compare.png` | live 移动端对比栏 + 面板内部横滚 |
| `jobs-sample-compare-desktop.png` | sample 岗位页 3 条对比桌面（无官方外链） |

## 6. 测量过程中发现并已修复的本次引入问题

1. 🟡 `site/static/site.css` `.jobs-compare-panel` 增加 `overflow: hidden;` —— 原仅 `min-width:0` 不足以防 620px 表格把移动文档 `scrollWidth` 撑到 620；修复后移动 390 展开对比 `docScrollWidth 390`。
2. 🟡 `site/static/site.css` `.job-list { display: grid; grid-template-columns: minmax(0, 1fr); }` + `.job-row { min-width: 0; }` —— 修复首页 sample 320px 视口 `innerWidth 323 > clientWidth 320`（隐式 auto 列被 `.job-row` 内容撑宽）。
3. 🟡 `site/static/site.css` `@media (max-width: 600px)` 内 `.job-tag, .job-flag { white-space: normal; }` —— 修复 sample 卡片 tag 不换行导致 `.job-head scrollWidth 275 > clientWidth 256`；修复后 320 视口 `wide: []`。
4. 🟡 `site/static/checker.js` compact change handler 拆为两行（`syncHomeHint()` + `syncNlcLicense(false)`）—— 保留 `test_m13.py` `test_05` 断言的 `if (sel === compactSel) syncHomeHint();` 字符串（否则该测试失败）。
5. 新增测试自身修正 3 处：`noindex,follow` 无空格匹配、`weekend_rule: "explicitly_free"` fixture、`page_terms()` 在 `COMPACT_JOBS_MODE="live"` 下调用。

修复后已重建 `.tmp/v2-b01/dist-{sample,live,off}` 与 `site/dist` 并严格串行重跑全部三模式门禁与专项测试（均 exit 0），CDP 最终一轮 `logErrors 0 / runtimeExceptions 0`。

## 7. NOT TESTED 与基线既有失败

**NOT TESTED**：
- 真实付款、发信、下载（NOT TESTED）。
- `.github/workflows/pr-ci.yml` 在 GitHub 实际运行（NOT TESTED，仅本地 PyYAML 校验；未 push）。
- 生产部署、KV 读写（NOT TESTED；未写 KV）。
- VPS / SSH（NOT TESTED）。
- `tools/jobs/tests/run_all.py`（NOT TESTED，会覆写 `docs/jobs/M5.1.1-Test-Results.json`）。
- M4.1 release candidate ZIP 重建与 `tools/test_m411.py`（未触碰未测）。

**基线既有失败（非本次引入；已在 pristine `main` 工作树 `15b8075f…` 复现确认；不在允许修改范围，未改）**：

| 测试 | 失败用例 | 现象 | 说明 |
| --- | --- | --- | --- |
| `tools/test_m1_homepage.py`（off 与 live） | `test_14_faq_and_changes_sections`、`test_31_sitemap_robots_headers_and_counts`、`test_32_canonical_and_noindex_unchanged` | 断言 375 HTML / 5 FAQ，main 实际 376 HTML（含 `/thanks/`）/ 6 FAQ | 仅 359–363 行 Findly 断言允许改动，已同步且 `test_13` 通过；其余 3 处未动 |
| `tools/test_m13.py`（off 与 live） | `test_09_seo_protection` | `6 != 5 : off`（FAQ 数量基线漂移） | `test_05` 已因本次修复通过；22 tests，1 failure |
| `tools/test_m2.py`（`python -B -X utf8 -m unittest tools.test_m2`，off 模式） | `test_01`、`test_07`、`test_10`、`test_11`、`test_12`、`test_15`、`test_21` | 376!=375、文案 “How these listings are checked” 缺失、43!=38、'empty'!='ok'、43!=38、文案 “does not apply on your behalf” 缺失、`(20,21,2) != (23,15,0)` | 基线数据/文案漂移；不在允许修改范围且不在 `pr-ci.yml` 步骤内，未改 |

**A21 保持 WAIVED / NOT TESTED (owner decision 2026-12-19)**。

## 8. 安全边界核对

- 仅本地分支 `feature/v2-b01-conversion-ux` 本地提交；未 `git push`、未 `gh pr create`、未合并 `main`、未触发 `deploy.yml`、未部署。
- 未写 KV、未改 GitHub 变量、未启停计划任务、未 SSH VPS；`data/jobs/locks` 0 文件；`\CompactIndex\JobsDailySync` 仍 Disabled。
- `origin/main` 仍 `15b8075f6ff748e401af54cb55bf711035df09d2`；两份未跟踪文档及 `docs/youtube/`、`marketing/youtube-assets/` 原样未碰；临时 worktree `.tmp/main-wt` 已移除。
