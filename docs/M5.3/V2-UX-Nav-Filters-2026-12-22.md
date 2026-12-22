# V2-UX-NAV-FILTERS — 全站长表筛选搜索 + 长页吸顶侧边栏目录导航（2026-12-22）

基线：`main @ 3b3e4689713461ebc7d3d60501c70235adbc316f`；分支 `feature/v2-ux-nav-filters`。仅本地开发与提交，未 push / 建 PR / 合流 / 部署 / 连 VPS / 写 KV / 改计划任务。

零 SEO 变动：live `sitemap.xml` 374 URL、67,789 bytes，SHA-256 `620817891bcf4f7a2b7ddf9ca5594f6d156f9bd9d79180c26dca86bbdc5f33ff`，与 main 基线逐字节一致；`<title>`、meta description、`<h1>`、canonical、JSON-LD、$39 Creem 外链与 `/jobs/remote-rn/` noindex 均未改动。

## 1. 交付内容

| 项目 | 结果 |
|---|---|
| `site/static/explore.js` | 新增，10,602 B（≤ 12 KB），零依赖、零外链请求、零 `innerHTML`；`textContent` 写计数；`defer` 渐进增强；仅在含筛选栏 / 页内目录 / 跳转条的页面由 `render_shell` 自动注入，首页 `/` 不加载 |
| 筛选 1：`/states/` | 搜索（州名 / 两字母代码）；区域胶囊 All (51) / South / West / Midwest / Northeast；`Active in compact` 下拉（All compacts / NLC / PSYPACT / Counseling / Social Work / PT / IMLC）；排序 State A-Z / Most active compacts / Fewest active compacts；51 行补 `data-state` / `data-code` / `data-region` / `data-compacts` / `data-active-count`；实时计数 `Showing X of 51 jurisdictions` + Reset + 空状态（含 Reset） |
| 筛选 2：`/compacts/<slug>/`（6 页） | 状态胶囊自动精确计数 All (51) / Active / Implementing / Pending / Not a member；搜索州名或缩写；排序 State A-Z / Status；51 行补 `data-state` / `data-code` / `data-status`；计数 `Showing X of 51 jurisdictions` + Reset + 空状态 |
| 筛选 3：`/pricing/` | 州胶囊 All (25) / CA (6) / NY (6) / FL (3) / IL (4) / MA (6)；类型胶囊 All types / Endorsement (14) / State application (11)；搜索专业、协议或州局名称；保留 25 行 `<tr data-route-state data-route-kind>` 与全部 6 `<td>` 结构；计数 `Showing X of 25 routes` + Reset + 空状态；全页 **0 个 `<form>`** |
| 筛选 4：`/changes/` | 协议胶囊 All / NLC / PSYPACT / Counseling / Social Work / PT / IMLC；分组切换 All / Confirmed / Upcoming；关键词搜索；14 张卡片补 `data-compact` / `data-change-group`；某分组全部卡片被隐藏时自动隐藏空分组区块，全空显示空状态；计数 `Showing X of 14 changes` + Reset |
| 筛选 5：`/dataset/` | 共享搜索框同时过滤 Field dictionary（16）+ State board licensing record fields（26）= 42 行；按字段名或说明匹配；计数 `Showing X of 42 fields` + Reset + 空状态 |
| 无 JS / 静态可读 | `.no-js .table-toolbar { display: none; }`；所有表格行与章节 100% 服务端渲染保留；全站新增筛选区均使用 `<div class="table-toolbar" role="search">` + `input[type=search]` + `select` + `button[type=button]`，零 `<form>` |
| 目录导航 1：`/compacts/<slug>/`（6 页） | 吸顶侧栏 TOC + Scrollspy；锚点按实际区块动态生成：Map `#map`、Video `#video`（仅 nlc / psypact）、All 51 jurisdictions `#states`、Official fees `#fees`、Overview & requirements `#overview`、Next steps `#next-steps`、Remote RN jobs `#rn-job-requirements`（仅 live/sample 的 nlc，off 模式自动省略）；保留既有 `#requirements` 与 compact 页 DOM `<svg>` 严格 == 1 |
| 目录导航 2：`/pricing/` | `#plans` / `#playbook-preview` / `#free-vs-paid` / `#supported-scope` / `#included-routes` / `#free-checklist-sample` / `#change-tracking` / `#compare-options` / `#pricing-faq` |
| 目录导航 3：`/guides/california-rn-endorsement/` | `#direct-answer` / `#pathway-diagram` / `#video` / `#questions` / `#checklist` / `#official-sources` / `#scope` / `#after-california-license`（jobs off 时自动省略） |
| 目录导航 4：`/method/` | `#four-steps` / `#four-statuses` / `#official-commissions` / `#what-gets-published` / `#limits-corrections` / `#jobs-data`（jobs off 时自动省略） / `#method-faq` |
| 目录导航 5：`/dataset/` | `#files` / `#license-boundary` / `#formal-citation`（无 DOI 构建自动切换 `#release-bundle-note`） / `#compact-fields` / `#board-fields` / `#how-to-cite` / `#dataset-scope` |
| 目录导航 6：`/terms/` | 原 `.terms-toc` 面板升级为统一 Sticky Sidebar TOC + Scrollspy；保留 `#about` / `#terms-of-use` / `#privacy-policy` / `#refund-policy` / `#corrections` / `#contact-support` 全部既有锚点与正文 |
| 目录导航 7：`/states/<state>/`（51 页） | `#state-compacts` / `#state-boards`（仅有州局记录的页面出现，无记录页面 TOC 自动省略）/ `#state-by-status` / `#bordering-states` |
| 目录导航 8：`/tools/checker/` | 不加第三栏，hero 下方单行紧凑横向跳转条 `.page-jump-bar`（Checker · Key numbers · Scope · Pathways · Excerpts · Popular checks · FAQ），小屏隐藏滚动条横滑，7 个锚点全部真实唯一 id，全页仍仅 1 个 checker `<form>` |
| 共用 TOC 结构 | 桌面 `≥ 1140px`：`.page-toc-shell` 网格 `220px minmax(0, 1fr)`，`.page-toc-rail { position: sticky; top: 88px; }`，`.page-toc-shell > *` 与 `.page-toc-body` 均 `min-width: 0` 防整页横向溢出；主列内 `.wrap { width: 100%; }`；Scrollspy 以 rAF 节流 scroll/resize 计算，`.is-active` + `aria-current="location"` + 2px 深青左竖线；中小屏 `< 1140px` 切换 `<details class="page-toc-mobile">`（默认折叠，点击链接自动收起）；`main [id] { scroll-margin-top: 84px; }` |
| CSS 整合 | `.table-toolbar select` 加入统一单箭头无原生样式选择器组（位于 `.field select` 前，保持既有 UI-BUGFIX 测试正则兼容）；新增控件圆角 6px / 胶囊 999px，无 > 8px 非胶囊圆角；沿用暖纸色票与编辑风 |
| 构建与缓存 | `copy_static_assets()` 复制 `explore.js → assets/explore.js`；`build_headers()` 新增 `/assets/explore.js → Cache-Control: public, max-age=3600`（单条，无 `/assets/*` 宽规则） |
| 新增单测 | `tools/test_v2_ux_nav_filters.py`（21 tests，含微修新增的 4 个 `[hidden]` CSS 选择器与占位符/跳转条吸顶断言）：五类筛选 DOM/data-*/零 form/静态行数 51/51/25/14/42、八类目录结构/锚点 100% 匹配/重复 id/防溢出 CSS/`<svg>`==1、explore.js 体积与注册/首页不加载、Node vm 沙盒对 /states/ /compacts/nlc/ /pricing/ /changes/ /dataset/ 行为断言、CI 24 步只读校验 |
| 只读 CI | `.github/workflows/pr-ci.yml` 在 `V2-EDITORIAL-POLISH checks` 后新增 `V2-UX-NAV-FILTERS checks`（`python -B -X utf8 tools/test_v2_ux_nav_filters.py`）：24 个 job 步骤（21 个 `run:`），`permissions: contents: read` 不变，PyYAML 校验通过 |

### 必要例外说明（既有测试文件计数同步）

任务同时硬性要求「pr-ci.yml 23 → 24 步」与「`tools/test_v2_editorial_polish.py` exit 0」，而该既有测试硬编码断言 `len(run_steps) == 20` 与 `len(steps) == 23`。二者无法同时满足，因此对 `tools/test_v2_editorial_polish.py` 仅做 2 行计数常量更新：`20 → 21`、`23 → 24`（及其报错字符串），**未删除或弱化任何断言**，其余既有测试文件零修改。

## 2. 三模式串行门禁与全量回归

环境变量带齐 pr-ci.yml 全部公开值（`COMPACT_CHECKOUT_PLAYBOOK_URL`、`COMPACT_DATASET_DOI_URL`、`COMPACT_SAME_AS_URLS`、`COMPACT_RELEASE_BUILD=1`、`COMPACT_PRODUCTION_RELEASE=1`）；严格串行 off → sample → live，每种模式均执行 `build.py → production_commerce_gate.py site/dist → test_gates.py → check_links.py`：

| 模式 | build | commerce gate | test_gates | check_links |
|---|---|---|---|---|
| off | 0 | 0（html_files 376） | 0（32 tests OK） | 0（PASS） |
| sample | 0 | 0（html_files 377） | 0（32 tests OK） | 0（PASS） |
| live | 0 | 0（html_files 377） | 0（32 tests OK） | 0（PASS） |

live `site/dist/sitemap.xml`：374 个 `<loc>`、67,789 B、SHA-256 `620817891bcf4f7a2b7ddf9ca5594f6d156f9bd9d79180c26dca86bbdc5f33ff`，与 main 逐字节一致。

全量离线回归（最终 live 构建上全部 exit 0）：

| 命令 | 结果 |
|---|---|
| `python -B -X utf8 tools/test_v2_ux_nav_filters.py` | 21 tests OK |
| `python -B -X utf8 tools/test_v2_editorial_polish.py` | 7 tests OK |
| `python -B -X utf8 tools/test_v2_ui_bugfix.py` | 8 tests OK |
| `python -B -X utf8 tools/test_v2_b01_conversion_ux.py` | 7 tests OK |
| `python -B -X utf8 tools/test_v2_a02_privacy_funnel.py` | 5 tests OK |
| `python -B -X utf8 tools/test_v2_a01_thanks_pricing.py` | 4 tests OK |
| `python -B -X utf8 tools/test_m53_jobs_seo_prep.py` | 6 tests OK |
| `python -B -X utf8 -m unittest tools.test_policy_freshness` | 11 tests OK |
| `python -B -X utf8 tools/test_data_gates.py --ci` | 14 tests OK |
| `python -B -X utf8 tools/test_playbook_gates.py` | 7 tests OK |
| `python -B -X utf8 tools/test_release_gates.py` | 6 tests OK |
| `python -B -X utf8 -m unittest discover -s tools/jobs/tests -t .` | 221 tests OK |
| `node tools/jobs/tests/js_harness.js` | 39/39 passed |
| `node tools/jobs/tests/test_m52_function.js` | 18/18 passed |
| `node tools/checker_regression.js site/static/checker.js site/dist/assets/data/checker.json .tmp/v2-ux-nav-filters/checker-regression.json baseline` | pass=true，15,606 组合（yes 6,522 / no 4,504 / not-yet 4,274 / same-state 306），failure_counts `{}` |

## 3. 真实 Chrome CDP 实测（live 构建，本地 gzip 静态服务）

真实 headless Chrome CDP 鼠标/键盘事件；测试结束后 `taskkill /T /F` 清理测试 Chrome 与其临时 profile。

### 3.1 交互实测

| 页面 | 实测结果 |
|---|---|
| `/states/` | 初始 51 行（Showing 51 of 51 jurisdictions）；真实键入 `Texas` → 1 行（TX，Showing 1 of 51）；清空 → 51；选 Compact=NLC → 40 行；点 West 胶囊 → 8 行（全部为 West 且 compacts 含 nlc）；点 Reset → 51 行，控件与计数复位 |
| `/compacts/nlc/` | 点 Implementing → 1 行（Massachusetts，Showing 1 of 51）；点 Not a member → 8 行；点 All → 51；键入 `CA` → 1 行 California；点击侧栏 `#fees` → 目标章 `#fees` 滚动到 top=84（84px scroll-margin），目录项 `.is-active` + `aria-current="location"`，rail `position: sticky`、top=88、宽 220px |
| `/pricing/` | 点 CA → 6 行（Showing 6 of 25）；点 Endorsement → 交集 2 行（CA + Endorsement）；点 Reset → 25 行；点击侧栏 `#included-routes` → top=84、目录项高亮、rail sticky top=88；全页 0 `<form>` |
| `/changes/` | 点 PSYPACT → 4 行（全部 data-compact=psypact，空 Upcoming 分组自动隐藏）；点 All + Upcoming → 1 行（New Mexico to begin processing IMLC applications on January 1, 2027）；点 Reset → 14 行，两个分组恢复显示 |
| `/dataset/` | 键入 `fee` → 8 行（Showing 8 of 42 fields）；Reset → 42 行（Showing 42 of 42 fields） |
| `/tools/checker/` | 跳转条 7 链接存在、`overflow-x: auto`；桌面点击 Pathways → `#pathway-comparison` top=84、高亮 `.is-active`；390 移动端跳转条内部可横滑（scrollWidth 579 > clientWidth 358），页面 0 横向溢出，点击 FAQ → top=84 |
| 其它 TOC 页（guide / method / terms / state CA） | 桌面 rail sticky top=88 / width=220；点击目标锚点全部 top=84、对应项 `.is-active` + `aria-current="location"`（guide `#checklist`、method `#limits-corrections`、terms `#privacy-policy`、state-ca `#state-by-status`）；390 移动端 rail 隐藏、`<details>` 默认折叠显示，点 summary 展开（links 8/7/6/4 可见），点首链接自动收起并滚动到 top=84，全程 0 横向溢出 |

### 3.2 移动限速 CWV（390×844，1.6 Mbps / 750 Kbps / 150 ms，CPU 4×，禁缓存）

| 页面 | LCP | LCP 元素 | CLS | 判定 |
|---|---:|---|---:|---|
| `/` | 1,632 ms | `P.field-hint field-hint-row` | 0 | 通过（≤2500 / ≤0.05） |
| `/pricing/` | 1,684 ms | `P.lead` | 0 | 通过（≤2500 / ≤0.05） |

（同一脚本此前多轮运行中 `/` 1,756–2,320 ms、`/pricing/` 1,848–2,464 ms、CLS 均为 0；初轮一次 `/pricing/` 2,900 ms 属宿主 CPU 抖动，隔离复测 5 次 FCP/LCP 1,452–2,368 ms，慢速网络模拟下由 FCP 波动导致。）

### 3.3 多视口与零错误

17 个页面（`/`、`/states/`、6 个 `/compacts/<slug>/`、`/pricing/`、`/changes/`、`/dataset/`、`/method/`、`/guides/california-rn-endorsement/`、`/terms/`、`/states/california/`、`/states/alaska/`、`/tools/checker/`）× 6 视口（1440×900、1280×800、1024×768、768×1024、390×844、320×700）= **102 组合**：横向溢出 0、console errors 0、runtime exceptions 0、外域请求 0、本地 4xx/5xx 0；首页 0 次加载 explore.js。

## 4. 截图（`.tmp/v2-ux-nav-filters/screenshots/`，未入库）

| 文件 | bytes |
|---|---:|
| `states-desktop-1440-filters.png` | 129,500 |
| `states-desktop-1440-filtered.png` | 122,736 |
| `states-mobile-390.png` | 49,146 |
| `compact-nlc-desktop-1440-toc.png` | 209,314 |
| `compact-nlc-table-filtered.png` | 157,284 |
| `pricing-desktop-1440-toc.png` | 163,486 |
| `pricing-routes-filtered.png` | 173,451 |
| `changes-desktop-1440-filtered.png` | 130,982 |
| `guide-ca-rn-desktop-1440-toc.png` | 150,782 |
| `method-desktop-1440-toc.png` | 164,070 |
| `dataset-desktop-1440-toc.png` | 108,058 |
| `state-ca-desktop-1440-toc.png` | 118,858 |
| `checker-desktop-1440-jumpbar.png`（附加） | 159,016 |
| `checker-mobile-390-jumpbar.png`（附加） | 72,663 |
| `terms-desktop-1440-toc.png`（附加） | 213,545 |

## 5. 安全边界核对

- 未 push、未建 PR、未合流、未部署；仅本地分支 1 次提交。
- 未触碰 `data/*.json`、`functions/*`、`wrangler.toml`、`.github/workflows/deploy.yml`、`tools/jobs/*`、`site/static/checker.js`、`site/static/jobs/remote-rn.js`、既有测试文件（除上述 `tools/test_v2_editorial_polish.py` 2 处步骤计数常量同步）、6 项本地未跟踪保留文件原样保留。
- `locks = 0`（`.git/index.lock` 不存在）；`JobsDailySync = Disabled`；测试 Chrome / headless 残留 = 0（仅用户桌面正常 Chrome 主进程树存在，未启动或终止用户浏览器）；`.tmp/` 与 `site/dist/` 均未入库。

## 6. 退回微修记录（V2-UX-NAV-FILTERS 微修，仅 3 项）

### 6.1 修复 `/changes/` 筛选后非匹配卡片仍可见（阻断 Bug）

- 根因：`site/static/site.css` 的 `.timeline-item { display: grid; ... }` 覆盖了浏览器默认 `[hidden] { display: none; }`，`explore.js` 虽正确设置了 `hidden` 属性，但卡片仍以 grid 渲染。
- 修复：在 V2-UX-NAV-FILTERS 区块新增
  `.timeline-item[hidden], [data-change-section][hidden], .table-empty[hidden], tr[hidden] { display: none !important; }`
- `tools/test_v2_ux_nav_filters.py` 新增 `test_hidden_attribute_display_rules`，离线断言整条规则存在且 4 个 `[hidden]` 选择器逐一出现并声明 `display: none !important;`。

### 6.2 搜索框 placeholder 精简

- `/states/` 与 `/compacts/<slug>/` 的搜索框 placeholder 由 `Search state or code (e.g. Texas or TX)` 改为 `Search state or code (e.g. TX)`。
- 真 Chrome 实测：1440px 输入框宽 228.9px、placeholder 文本宽 179px；390px 输入框宽 310px、placeholder 179px，均完整显示无截断。

### 6.3 `/tools/checker/` 跳转条真正吸顶

- `.page-jump-bar` 增加 `position: sticky; top: 64px; z-index: 40;`；checker 页 `render_shell` 增加 `body_class="page-checker"`，新增 `.page-checker main [id] { scroll-margin-top: 120px; }`；桌面端 `.page-checker .checker-page-grid .info-stack { top: 120px; }`（保留既有 `.checker-page-grid .info-stack { position: sticky; top: 88px; }` 字面与 `test_v2_ui_bugfix.py` 8/8 OK）。
- 真 Chrome 实测：跳转条高度 45.2px，吸顶后 `rect.top=64`、`bottom=109.2`；info-stack 吸顶 top=120 位于跳转条下方无遮挡；1440 与 390 点击 Pathways 后链接 `.is-active` + `aria-current="location"`，`#pathway-comparison` section top≈120，H2 top=211.5（桌面）/176.9（移动），未被遮挡，页面 0 横向溢出。

### 6.4 微修验证结果

- 三模式串行门禁（off / sample / live，带齐全部公开 env）：每模式 `build.py → production_commerce_gate.py → test_gates.py → check_links.py` 全部 exit 0；`test_gates` 32 tests OK；live `sitemap.xml` 374 URL、67,789 B、SHA-256 `620817891bcf4f7a2b7ddf9ca5594f6d156f9bd9d79180c26dca86bbdc5f33ff` 逐字节一致。
- 关键回归：`test_v2_ux_nav_filters.py` 21 OK、`test_v2_editorial_polish.py` 7 OK、`test_v2_ui_bugfix.py` 8 OK、`test_v2_b01_conversion_ux.py` 7 OK、`test_v2_a02_privacy_funnel.py` 5 OK。
- 真 Chrome CDP（1440×900 / 390×844，本地 gzip 服务，测后清理 headless Chrome）：
  - `/changes/`：点击 PSYPACT 后 `getComputedStyle(card).display !== "none"` 的卡片严格 **4** 张，`data-compact` 全部为 `psypact`（chg-001/002/004/003）；PT 卡片 `chg-014` computed display = `none`；`[data-change-section="upcoming"]` computed display = `none`；计数 `Showing 4 of 14 changes`。点击 All + Upcoming 后可见卡片严格 **1** 张（`imlc`，chg-013），`confirmed` 分组 display = `none`，计数 `Showing 1 of 14 changes`。
  - `/states/`：placeholder 完整可读无截断（1440 / 390 均通过文本宽度测量）。
  - `/tools/checker/`：1440 与 390 跳转条吸顶 `top=64`、Pathways 胶囊高亮、标题未被遮挡、0 横向溢出；全程 0 console errors、0 runtime exceptions、0 外域请求。
- 更新截图：`changes-desktop-1440-filtered.png`（130,982 B）、`states-desktop-1440-filters.png`（129,500 B）、`checker-desktop-1440-jumpbar.png`（159,016 B）；附加 `checker-mobile-390-jumpbar.png`（72,663 B）。
- 资产校验（LF，无 CRLF）：`site/static/site.css` 135,830 B SHA-256 `20cab13363292321fd0073edaea22703f220d6b7842446711289e1c4f6eb3bce`；`site/static/explore.js` 10,602 B SHA-256 `ffe2ef9ac8de483536e08ff1dbcefc77b6c70ad97c8006f09cbf198529c2786e`。
