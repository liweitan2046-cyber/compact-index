# V2-A02：隐私与请求收紧（P1-04）

- 日期：2026-12-21
- 分支：`feature/v2-a02-privacy-funnel`（基线 `main == origin/main == 8eacb41053636d5d15a742f536effdc9e3879af5`；仅本地提交，未 push、未建 PR、未合并 main）
- 状态：待总指挥独立工程验收
- A21：**WAIVED / NOT TESTED (owner decision 2026-12-19)**（未改写为 PASS）

## 1. 范围与边界

允许修改的文件（全部落在本地提交）：

| 文件 | 变更 |
| --- | --- |
| `site/static/funnel.js` | 漏斗请求 `referrerPolicy:'no-referrer'`；`dataLayer` 仅记录页面路径 |
| `site/static/jobs/remote-rn.js` | 自由文本搜索 `q` 移出 URL；仅内存 + 当前标签页 `sessionStorage`（`compact-rn-jobs-view`）；旧 `?q=` 读一次后立即剥离；存储异常降级；Clear all 同步清空 |
| `site/static/nav.js` | 视频点击加载轻量脚本（仅主动点击后 `createElement('iframe')` 挂载） |
| `site/static/site.css` | 仅追加视频占位/已加载样式（`.video-embed`、`.video-placeholder-card`、`.video-placeholder-note`、`.video-load-btn`、`.video-frame`） |
| `site/build.py` | 全站页脚去 Findly 图片热链（纯文本外链）；4 页 YouTube 点击加载占位卡片；`<head>` 增加 `<meta name="referrer" content="origin">`；`/terms/#privacy-policy` 与 `terms_jobs_privacy` 文案对齐 |
| `tools/jobs/tests/js_harness.js` | 保留 J01–J30，追加 J31–J34（34 cases） |
| `tools/test_v2_a02_privacy_funnel.py` | 新增，5 tests |
| `.github/workflows/pr-ci.yml` | 仅追加 1 步 `V2-A02 privacy and funnel checks`（19 → 20 steps；权限仍 `contents: read`；零密钥零部署） |
| `docs/M5.3/V2-A02-Privacy-Funnel-2026-12-21.md` | 本报告 |
| `docs/CompactIndex-V2-Tracker.md` | 追加 V2-A02 章节 |

未触碰：`site/static/funnel.js` 以外既有门禁断言（`tools/test_gates.py`、`check_links.py`、`production_commerce_gate.py`、`test_release_gates.py`、`test_playbook_gates.py` 零修改）；`deploy.yml`、`functions/*`、`wrangler.toml`、`data/*.json`、`data/jobs/sources.json`、`data/jobs/store/*`、`docs/M4.1/release-candidate/*`、`tools/test_m411.py`、`site/build.py` 之外的既有页面逻辑未越界；两个未跟踪文档 `docs/CompactIndex-Gemini-Handoff-2026-12-19.md` 与 `docs/CompactIndex-V2-Audit-2026-12-20.md` 保持未跟踪未改；未运行 `daily_sync_job`、未写 KV、未 SSH VPS、未改 `\CompactIndex\JobsDailySync`（仍 Disabled，`data/jobs/locks` 0 文件）；未 push、未建 PR、未合并 main、未部署生产、未测试真实付款或发邮件。临时产物全部在 `.tmp/v2-a02-verify/`（gitignored，未入库）。

## 2. 实施要点

### 2.1 漏斗请求与 `dataLayer`（`site/static/funnel.js`）
- `fetch('/__funnel/' + encodeURIComponent(name), {method:'GET', mode:'no-cors', cache:'no-store', keepalive:true, referrerPolicy:'no-referrer'})`：所有漏斗请求不再携带页面 URL 作为 Referer。
- `window.dataLayer.push(Object.assign({event:name}, detail||{}))`：四类事件 detail 只含 `page: location.pathname`（`creem_checkout_click` 另含固定值 `target:'creem_checkout'`）；绝不记录完整结账 URL、查询串、`checkout_id` 或订单号；源码不含 `location.search`/`location.href`/`a.href`/`document.referrer`/`document.cookie`。
- 保持：四类事件（`pricing_view`、`creem_checkout_click`、`pricing_click`、`checker_result`）、同页去重（`name + JSON.stringify(detail)`）、`window.ciTrack` 全局、点击捕获阶段委托、`MutationObserver` 监听 `[data-checker-result]`。
- 服务端/构建侧不变：`/__funnel/*` 保持 `X-Robots-Tag: noindex, nofollow` + `Cache-Control: no-store`，构建仍生成 4 个静态占位文件（内容 `ok\n`）。

### 2.2 自由文本搜索移出 URL（`site/static/jobs/remote-rn.js`）
- `toQuery(state)` 不再输出 `q`；受控筛选与排序（compact/state/license/residence/timezone/specialty/employer/sort）照旧写入 URL，便于分享/恢复。
- `parseQuery(search)` 仍解析 `q` 到内存状态 `filterState.q`；`hasQParam(search)` / `stripQParam(search)`（保留其余参数原样、支持 `%71` 编码键与重复 key）。
- 启动时（`boot()`）若 URL 含 `q`：解析后立即 `history.replaceState(history.state || null, "", pathname + stripQParam(search) + hash)`，旧链接只读一次、应用过滤后即剥离 `q`，保留其余合法枚举参数与 hash；`history` 不可用时 try/catch 降级。
- 持久化：`buildStoredView(search, scrollY, at, expandedIds, q)` 写入 `sessionStorage` 键 `compact-rn-jobs-view`，`q` 与 URL `search` 分开存；`sanitizeStoredView` 校验 `search` 一致与 `at` 6 小时内；`storeView`/`loadStoredView` 均 try/catch，`sessionStorage` 抛 `SecurityError` 时返回 `false`/`null`，页面筛选、搜索、Clear all 全部照常工作。
- 恢复：同标签页刷新或浏览器返回时 `applyStoredQ` 仅在当前 `filterState.q` 为空时从存储视图恢复 `q` 到内存与搜索框；`popstate` 保留内存 `q`、重解析 URL 后回填，若地址栏含 `q` 再 `replaceState` 剥离。
- Clear all / 移除 `q` chip：同时清空内存 `filterState.q`、搜索框与存储视图中的 `q`（`saveView()` 持久化 `q:""`）。
- 全程不使用 `innerHTML`（既有文本节点渲染方式未改）。

### 2.3 页脚去 Findly 图片热链（`site/build.py`）
- `site_footer()` 的 `footer-featured` 行改为纯文本外链：`<a href="https://findly.tools/compactindex" target="_blank" rel="noopener">Findly</a>`，无 `utm_source`/`utm_medium`、无 `<img>`、无 `findly-tools-badge` 资源引用（原约 1494 行热链图与 UTM 链接移除）。
- live 构建校验：377 个 HTML 中 `findly-tools-badge` 0 页，`https://findly.tools/compactindex` 文本链接 377 页。

### 2.4 4 页 YouTube 点击加载占位（`site/build.py` + `nav.js` + `site.css`）
- 适用页：`/compacts/nlc/`、`/compacts/nlc/california/`、`/compacts/psypact/`、`/guides/california-rn-endorsement/`（`VIDEO_EMBEDS` 4 项）。
- 初始 HTML：无 `<iframe>`、无 YouTube 脚本/图片/预连接；占位卡片含告知文案 “Optional video: clicking the button loads the video from YouTube (youtube-nocookie.com) and sends a network request to Google/YouTube.” 与按钮 `<button type="button" class="btn btn-outline video-load-btn" data-video-load data-embed-src="https://www.youtube-nocookie.com/embed/{vid}" data-video-title="{esc(title)}">Load YouTube video</button>`。
- 按钮属性保留 `https://www.youtube-nocookie.com/embed/{vid}`，`video_embed_node()` 的 `VideoObject` JSON-LD（`embedUrl`/`contentUrl`）不变；`tools/test_gates.py` 既有断言零修改 PASS。
- `nav.js` 第二个 IIFE：仅在点击 `[data-video-load]` 且 `data-embed-src` 以 `https://www.youtube-nocookie.com/embed/` 开头时，`document.createElement("iframe")` 设置 `src`、`title`、`allowfullscreen`、`referrerpolicy="strict-origin-when-cross-origin"`、`class="video-frame"`，清空占位容器并挂载；全程无 `innerHTML`。
- `site.css` 追加 16:9 响应式占位与已加载样式，移动端 600px 以下收紧内边距；不影响既有布局。

### 2.5 隐私披露对齐（`site/build.py` `/terms/#privacy-policy` 与 `terms_jobs_privacy`）
- 首段：不再写 “Compact Index is a static reference website.”，改为 “Compact Index is primarily a static reference website …”，明确两个同源动态端点：远程 RN 岗位对比页请求 `/api/jobs/remote-rn`，少数页面发送 Analytics 所述同源漏斗请求。
- Analytics 节：列明 4 类同源漏斗请求 `/__funnel/pricing_view`、`/__funnel/pricing_click`、`/__funnel/creem_checkout_click`、`/__funnel/checker_result`；仅用于托管商 zone analytics 的聚合路径计数、不证实成交、不发送搜索词/订单号/结账标识；请求使用 no-referrer；浏览器侧事件（如 `window.dataLayer`）只含页面路径、绝不含完整结账 URL 或查询串；明确 “The absence of cookies does not mean that no technical request data is processed.”
- Job listing search and browser storage / `terms_jobs_privacy`（仅 sample/live 输出）：受控筛选与排序保留在 URL；自由文本搜索仅暂存内存与当前标签页 `sessionStorage`（键 `compact-rn-jobs-view`，关标签清除）、绝不写入 URL；旧链接带搜索参数只应用一次并立即从地址栏移除；存储视图含 URL 查询、滚动位置、展开卡片、时间戳与自由文本搜索；浏览器阻止 `sessionStorage` 时筛选与搜索仍可用；列表页请求同源 `/api/jobs/remote-rn`；打开雇主链接不附加搜索文本或筛选；不索取简历/执照号/账号。保留既有 token（`not an employer&rsquo;s offer, decision or endorsement`、`confirm both with the employer and the relevant state board`、sample 的 `not live openings` 等）。
- Email / corrections 节：增加操作提示——不要发送患者资料、执照号、身份证件或个人申请文件；如误发可邮件要求删除支持往来记录（保留原子串 `do not send patient information, license numbers, identity documents`）。
- Third-party services 节：4 页可选视频为点击加载占位，页面打开时不请求 YouTube iframe/脚本/图片；仅主动点击后才向 `youtube-nocookie.com` 获取视频并向 Google/YouTube 发起网络请求；明确隐私增强模式减少 YouTube 存储、但不等于“无数据传输”。
- 未改任何锚点 ID、未改 `/terms/` 页面外链/内链数量结构、未改 `POLICY_UPDATED`。
- `<head>` 增加 `<meta name="referrer" content="origin">`（位于 `<meta charset="utf-8">` 后）：使同源静态子资源请求 Referer 只带 origin，避免 `/pricing/?checkout_id=…` 的查询串随子资源 Referer 发送。

### 2.6 新增/扩展测试与 PR CI
- `tools/test_v2_a02_privacy_funnel.py`（5 tests）：funnel 源码与 Node vm 行为（4 URL、`referrerPolicy=no-referrer`、dataLayer 精确 detail、无泄漏 token）；页脚无 `<img>`/badge/utm 且 dist 全量 HTML 无 badge；4 页无 `<iframe>` + 占位按钮属性 + `VideoObject` + ND 州页无视频；`/terms/` 6 锚点与新披露 token 全覆盖且无旧 “is a static reference website.”；`_headers` `/__funnel/*` noindex + no-store 与 `/jobs/remote-rn/`。
- `tools/jobs/tests/js_harness.js` 追加 J31–J34：`toQuery` 忽略 `q` 保留受控筛选；`?q=` 解析一次 + `stripQParam` 各类参数组合（含 `%71`、中间/末尾/仅 `q`）；`buildStoredView`/`sanitizeStoredView` 保存与 6h/search 匹配校验、80 字符截断；`storeView`/`loadStoredView` 抛错降级与 Clear all 后 `q:""`。
- `.github/workflows/pr-ci.yml`：在第 11 步追加 `python -B -X utf8 tools/test_v2_a02_privacy_funnel.py`；PyYAML 校验通过，顶层 keys `name/on/permissions/concurrency/jobs`，顶层与 job `permissions: {'contents': 'read'}`，20 steps，`secrets.` 0 处、`vars.` 0 处。

## 3. 全量单测（严格串行，全部 exit 0）

| 套件 | 结果 | 耗时 |
| --- | --- | --- |
| `python -B -X utf8 -m unittest discover -s tools/jobs/tests -t .` | **212 tests OK** | 28.155s |
| `node tools/jobs/tests/js_harness.js` | **34/34**（`all_passed: true`，J01–J34） | — |
| `node tools/jobs/tests/test_m52_function.js` | **18/18**（`all_passed: true`） | — |
| `python -B -X utf8 -m unittest tools.test_policy_freshness` | **11 tests OK** | 0.238s |
| `python -B -X utf8 tools/test_m53_jobs_seo_prep.py` | **6 tests OK** | 1.082s |
| `python -B -X utf8 tools/test_v2_a01_thanks_pricing.py` | **4 tests OK** | 2.487s |
| `python -B -X utf8 tools/test_v2_a02_privacy_funnel.py` | **5 tests OK** | 0.928s |

## 4. 三模式门禁（严格串行，PowerShell 运行，环境变量对齐 `deploy.yml`，`OVERALL_EXIT=0`）

| 模式 | 步骤 | 结果 |
| --- | --- | --- |
| `off` | 5 步 | 全 exit 0：build HTML **376**、sitemap **374**、`jobs.mode=off` commerce PASS；`production_commerce_gate.py` PASS（376 files, 26 playbook links）；`test_data_gates.py --ci` 14 tests OK（6.606s）；`test_gates.py` **32 tests OK**（74.407s）；`check_links.py` `RESULT: PASS`（376 pages, 374 sitemap URLs, 0 errors） |
| `sample` | 5 步 | 全 exit 0：build HTML **377**、sitemap **374**、`jobs.mode=sample` commerce PASS；commerce gate PASS（377 files）；`test_data_gates.py --ci` 14 tests OK（6.561s）；`test_gates.py` **32 tests OK**（69.808s）；`check_links.py` PASS（377 pages, 374 sitemap URLs, 0 errors） |
| `live` | 9 步 | 全 exit 0：build HTML **377**、sitemap **374**、`jobs.mode=live` commerce PASS；commerce gate PASS（377 files）；`test_data_gates.py --ci` 14 tests OK（6.732s）；`test_gates.py` **32 tests OK**（76.507s）；`check_links.py` PASS（377 pages, 374 sitemap URLs, 0 errors）；`build_release_bundle.py` 28 files（`compact-index-dataset-v0.1.0.zip` 53,759 bytes）；`build_playbook_product.py` `Compact-Index-Playbook-v0.1.0.zip` 30,647 bytes；`test_release_gates.py` 6 tests OK（2.268s）；`test_playbook_gates.py` 7 tests OK（0.249s） |

最终 `site/dist` 为最新 **live** 构建：377 HTML；`findly-tools-badge` 0 页、`https://findly.tools/compactindex` 377 页；4 页均 `iframe=0`、`data-embed-src=1`、`"@type":"VideoObject"` 存在、`Load YouTube video` 文案 1 处、`youtube-nocookie.com/embed/` 2 处（JSON-LD + 按钮属性）；`/terms/` 含全部新披露 token；`assets/funnel.js` 含 `referrerPolicy:'no-referrer'`、`assets/remote-rn.js` 含 `stripQParam`/`hasQParam`、`assets/nav.js` 含 `data-video-load`；sitemap 374 条；`/jobs/remote-rn/` 仍 `noindex, follow` 且不在 sitemap；`/thanks/` 不在 sitemap。未放宽任何门禁断言、未修改既有测试文件。

## 5. 真实 Chrome 网络与隐私实测

环境：`Chrome/158.0.8127.37`（`--headless=new` + CDP，Node 22 内置 WebSocket/fetch）；本地只读服务 `127.0.0.1:8793` 托管 live `site/dist`，同源 `/api/jobs/remote-rn` 返回 `data/jobs/published/remote-rn.json` 快照（41 条 / 12 雇主 / `generated_at=2026-12-21T01:48:53Z`），`/__funnel/*` 返回 204 并记录请求路径与 Referer 头；桌面 1440×900、移动 390×844 DPR2；**130/130 断言通过**，`errors: []`，`apiHits: 7`，截图 14 张（均在 `.tmp/v2-a02-verify/`，gitignored）。

### 5.1 页面加载外域请求与漏斗 / dataLayer

| 场景 | findly.tools | youtube-nocookie.com | youtube.com | ytimg.com | google.com | 其他外域 | 溢出 / 错误 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 首页 `/` 桌面 | 0 | 0 | 0 | 0 | 0 | 0（`{}`，11 请求） | 1425 ≤ 1440 / 0 |
| 首页 `/` 移动 | 0 | 0 | 0 | 0 | 0 | 0（`{}`） | 390 ≤ 390 / 0 |
| `/pricing/?checkout_id=chk_secret_999` 桌面 | 0 | 0 | 0 | 0 | 0 | 0（`{}`） | 1425 ≤ 1440 / 0 |
| 指南页 `/guides/california-rn-endorsement/` 点击前 桌面 | 0 | 0 | 0 | 0 | 0 | 0（`{}`） | 1425 ≤ 1440 / 0 |
| 指南页 点击前 移动 | 0 | 0 | 0 | 0 | 0 | 0（`{}`） | 390 ≤ 390 / 0 |
| 指南页 点击后 桌面 | 0 | 1（`www.youtube-nocookie.com`） | 0 | 0 | 0 | 0 | 1425 ≤ 1440 / 0 |
| 指南页 点击后 移动 | 0 | 1（`www.youtube-nocookie.com`） | 0 | 0 | 0 | 0 | 390 ≤ 390 / 0 |

- 首页 `findly <img>` 数量 **0**（无图片热链）。
- `/pricing/?checkout_id=chk_secret_999`：
  - 服务端收到的漏斗请求仅 `[{path:"/__funnel/pricing_view", method:"GET", referer:""}]`；`funnelRefererEmpty: true`、`badRefererCount: 0`。
  - `window.dataLayer = [{event:"pricing_view", page:"/pricing/"}]`；不含 `chk_secret_999`、`checkout_id`、`?`、`utm_`、`http`。
  - 非 Document 子资源/漏斗/fetch 请求的 URL 与 Referer 含 `chk_secret_999` 数量 **0**（`requestLeaksNonDocument: []`）；仅用户自身输入的文档导航 1 次（`documentNavigationLeak: 1`），同源子资源 Referer 只带 origin。
  - V2-A01 行为保持：`checkout_id` 非空时 `#checkout-thanks` 可见（`boxShown: true`）。

### 5.2 YouTube 点击加载（指南页，`6mzR9p7BdvE`）

| 状态 | iframe 数 | 按钮 / 占位 | 说明 | 溢出 / 异常 |
| --- | --- | --- | --- | --- |
| 点击前 桌面 / 移动 | 0 / 0 | `Load YouTube video` 可见；`data-embed-src="https://www.youtube-nocookie.com/embed/6mzR9p7BdvE"`；占位文案含 “YouTube (youtube-nocookie.com)” 与 “Google/YouTube” | 无任何 YouTube 域请求 | 1425≤1440 / 390≤390；0 |
| 点击后 桌面 | 1 | 占位已替换（`boxLoaded: true`、`btnGone: true`）；`src="https://www.youtube-nocookie.com/embed/6mzR9p7BdvE"`；`title="California Nurse Salary $150K — But Your License Won't Work There"`；`allowfullscreen: true`；`referrerpolicy="strict-origin-when-cross-origin"` | 唯一外域 `www.youtube-nocookie.com` | 帧 1138×640；1425≤1440；0 |
| 点击后 移动 | 1 | 同上 | 唯一外域 `www.youtube-nocookie.com` | 帧 324×182；390≤390；0 |

### 5.3 RN 岗位页 `q` 隐私与降级矩阵（`/jobs/remote-rn/`，41 条快照）

| 步骤 | URL `location.search` / 地址栏 | 卡片 | 搜索框 | 存储视图 `q` | 泄漏计数 |
| --- | --- | --- | --- | --- | --- |
| 初始加载 | `""` / `/jobs/remote-rn/` | 41 | `""` | 无（`null`） | — |
| 输入合成文本 `Devoted_Privacy_Test_999` | `""`（无 `q=`、无合成文本） | 0（no-results 显示） | 保留全文；chip `Search: Devoted_Privacy_Test_999 ×` | `q:"Devoted_Privacy_Test_999"`，`search:""` | 请求 URL/Referer 含文本 **0**；服务端记录 **0**；漏斗 **0** |
| 输入 `Devoted` | `""` | 3 | `Devoted` | `q:"Devoted"` | — |
| 叠加点击 `Compact required` | `"?license=required"`，href `…/jobs/remote-rn/?license=required` | 2 | `Devoted` | `search:"?license=required"`, `q:"Devoted"` | 请求含搜索文本 **0** |
| 刷新（同标签页） | `"?license=required"`（地址栏无搜索词） | 2 | `Devoted`（从 `sessionStorage` 恢复） | `q:"Devoted"` | 0 错误 |
| 浏览器返回 | `""`（无 `q=`） | 3 | `Devoted`（内存保留） | `search:"?license=required"`, `q:"Devoted"` | 0 错误 |
| Clear all | `""` | 41 | `""`；chips `""` | `q:""`、`search:""` | — |
| 旧链接 `?q=Legacy_Query_888&license=required` | 初始导航为旧链接（服务端文档导航 1 次，为用户自身输入）；启动后立即 `replaceState` 为 `"?license=required"` | 0（按 Legacy 过滤，no-results） | `Legacy_Query_888`；chips `Search: Legacy_Query_888 × \| Compact required ×` | `q:""`（旧 URL 的 `q` 不写入存储） | 后续请求/Referer **0**；服务端非文档请求 **0**；漏斗 **0** |
| 禁用 `sessionStorage`（getter 抛 `SecurityError`） | `""` | 输入 `Devoted` → 3 | `Devoted` | 读取抛错 `ERR:SecurityError` | `threw:false`；console/page/log/HTTP 错误全 0 |
| 禁用存储 + 受控筛选 | `"?license=required"` | 2；Clear all → 41 | `Devoted` | 抛错降级 | 0 错误 |
| 移动端 390×844 输入 `Devoted` | `""`（地址栏无搜索词） | 3 | `Devoted` | `q:"Devoted"` | 390 ≤ 390；0 错误 |

### 5.4 `/terms/#privacy-policy` 双端渲染

- 桌面 1440×900 与移动 390×844：隐私节可见；新披露内容全部命中（`hasStatic` 主体静态 + `/api/jobs/remote-rn`、`hasFunnel` 4 类 `/__funnel/*` + 聚合计数 + 不证实成交 + no-referrer + dataLayer 仅路径、`hasNoReferrer`、`hasCookies` 无 Cookie 不等于无技术请求处理、`hasSearchStorage` `compact-rn-jobs-view` + 不写 URL + 旧链接移除 + 存储阻止降级、`hasVideo` 点击加载占位 + youtube-nocookie + Google/YouTube + 隐私增强不等于无数据传输、`hasTip` 不发送患者资料/执照号/证件 + 可申请删除支持往来）；双端无横向溢出（1425≤1440、390≤390），console/page/Log/HTTP 错误全 0。

## 6. 截图清单（`.tmp/v2-a02-verify/`，gitignored 未入库）

| 文件 | 尺寸（px） | 字节 |
| --- | --- | --- |
| `desktop-home.png` | 1440×900 | 101,939 |
| `mobile-home.png` | 780×1688 | 145,953 |
| `desktop-pricing-checkout.png` | 1440×900 | 120,475 |
| `desktop-guide-placeholder.png` | 1440×900 | 132,268 |
| `desktop-guide-video-loaded.png` | 1440×900 | 925,912 |
| `mobile-guide-placeholder.png` | 780×1688 | 249,898 |
| `mobile-guide-video-loaded.png` | 780×1688 | 401,457 |
| `desktop-rn-q-synthetic.png` | 1440×900 | 99,851 |
| `desktop-rn-q-filter.png` | 1440×900 | 111,377 |
| `desktop-rn-legacy-q.png` | 1440×900 | 99,732 |
| `desktop-rn-storage-blocked.png` | 1440×900 | 105,340 |
| `mobile-rn-q-search.png` | 780×1688 | 175,894 |
| `desktop-terms-privacy.png` | 1440×900 | 150,341 |
| `mobile-terms-privacy.png` | 780×1688 | 235,054 |

（移动端截图为 390×844 DPR2，输出 2× 像素。）

## 7. NOT TESTED / 已知观察 / 声明

- **NOT TESTED**：真实付款、真实发信、下载交付（未测）；`.github/workflows/pr-ci.yml` 在 GitHub 上的实际运行（未 push，仅本地静态 + PyYAML 校验）；生产部署与 KV 写入（未测）；VPS/SSH（未测）；M4.1 候选 ZIP 重建与 `tools/test_m411.py`（禁止触碰，未改未跑）。
- **已知观察（非门禁旧测试）**：`tools/test_m1_homepage.py:359-360` 仍断言旧版页脚 Findly `utm_source` 链接与 `findly-tools-badge-light.svg` 图片，与本次“去图片热链/去 utm”目标相反；该文件不在允许修改范围、也不在 `pr-ci.yml` 或三模式门禁内，未修改也未运行，留待后续单独授权同步。另 `tools/test_m3.py` 等旧审计脚本中的部分旧表述同样不在门禁内；新 `terms_jobs_privacy` 已刻意保留其全部关键 token。
- **未触碰**：`deploy.yml`、`functions/*`、`wrangler.toml`、`data/*`、`docs/M4.1/release-candidate/*`、`tools/test_m411.py`、所有既有门禁测试文件、两个未跟踪文档（保持未跟踪原样）；`\CompactIndex\JobsDailySync` 仍 Disabled；`data/jobs/locks` 0 文件；未运行 `daily_sync_job`、未写 KV、未 SSH、未 push/merge/部署。
- **A21**：保持 **WAIVED / NOT TESTED (owner decision 2026-12-19)**，未执行 5 人测试，未写成 PASS。
