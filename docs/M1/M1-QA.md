# M1 首页信息架构与视觉重构 — 验收自测报告

日期：2026-12-18
分支：`feature/v2-homepage`（本地阶段性提交，未推送）
基线：合并 `origin/main`（`9ba97a3`）后的提交 `7761065`，保留招聘分支 `feature/v2-jobs-data-system`（`a072222`）全部成果与远程 main 的 Twelve Tools / Findly 外链规则，无冲突合并
状态：**开发、自测、回归、截图、文档完成；停止在待独立验收状态。** 未合并 main、未推送、未部署生产、未开启生产定时、未修改 $39 商品与支付流程、未开启 $19 招聘提醒。

## 一、强制验收标准逐项结论（M1-01 ~ M1-18）

| 编号 | 验收项 | 结论 | 关键证据 |
|---|---|---|---|
| M1-01 | 首页首次访问能够清晰理解跨州职业执照查询用途 | PASS（自测） | H1 "Check your path to practice in another state."、导语、独立声明与三项事实列表；1440×900 首屏完整包含查询卡片（`screenshots/after-desktop.png`）；`tools/test_m1_homepage.py::test_01/02/11` |
| M1-02 | 核心查询功能优先于招聘、指南及商品 | PASS（自测） | DOM 与视觉顺序为 查询 → 职业目录 → 州/协议探索 →（仅非 off）招聘 → 政策 → 指南/方法 → Playbook → FAQ → 独立声明；`test_01` 校验 H2 顺序；`after-desktop-full.png` |
| M1-03 | 六个职业协议类别使用真实数据且入口有效 | PASS（自测） | `#professions` 六行 `a.dir-row` 均由 `counts_for()` 实时计算（如 NLC 40 Active / 1 Implementing / 2 Pending / 8 Not a member）；`test_09` 校验 6 行与 6 个 `/compacts/<slug>/` 链接；`screenshots/sec-professions.png` |
| M1-04 | 桌面及移动端导航操作正常 | PASS（自测） | 浏览器实测：390px 打开菜单 `aria-expanded=true`、面板 `display:flex`、6 个链接、焦点进入 "License Checker"；`Escape` 后 `aria-expanded=false`、面板隐藏、焦点回到 `.nav-toggle`；放大到 1440px 自动关闭；`test_03/04/05/06`；`screenshots/mobile-navigation.png` |
| M1-05 | 核心查询器原有功能及业务判断不退化 | PASS | `checker.js` 与 `assets/data/checker.json` 未改动（字节数 33,376 / 200,184 与改版前一致）；`checker_regression.js` 15,606 组合 `pass=true`、0 失败；深链 `?compact=nlc&home=TX&target=CA` 自动出结果 "No — California is not an NLC state"；6 个预设全部返回预期类型（no/yes/not-yet/no/no/no）；首页内联提交结果正确；`test_07/08` |
| M1-06 | 招聘 off、sample、live 模式正确隔离 | PASS（自测） | off：`rn-examples`、`data-jobs-mode`、`job-row` 出现 0 次，无 `/#rn-examples`；sample：`data-jobs-mode="sample"`、3 张 `Research example` 卡片、无站外链接；live（本地验证数据）：`data-jobs-mode="live"`、3 张 `Verified` 卡片，TTL/截止/非远程/同雇主重复均被过滤；`test_20/21/22/25`；`screenshots/jobs-off.png`、`jobs-sample.png`、`jobs-live-local.png` |
| M1-07 | 招聘接口异常不影响执照查询 | PASS（自测） | 空数据目录构建：`jobs-notice is-error` 提示 "Verified job summaries are temporarily unavailable. The license checker above is unaffected."，0 张卡片；浏览器在 error 构建中提交 NLC TX→CA 仍得到 "No — California is not an NLC state" 与 4 条链接；无有效岗位时显示 empty 提示且无错误样式；`test_23/24`；`M1-Browser-Audit.json` `error_mode_checker_check`；`screenshots/jobs-error.png` |
| M1-08 | 原有 374 个 URL 保持有效 | PASS | 375 HTML / 374 sitemap URL 与改版前逐文件、逐条同序；`check_links.py` PASS（死链 0、缺失资源 0、无效锚点 0、非法外链 0、sitemap 错误 0）；`test_30/31/35` 逐条校验首页与 7 个核心页内部链接目标存在 |
| M1-09 | 原商品、支付及免费查询路径保持正常 | PASS | `#playbook` 保留 $39、"one-time"、交付说明、`/pricing/` 链接与购买声明；`/pricing/`、`/terms/` 等 373 页正文与改版前逐字节一致（仅公共导航/页脚变化）；`test_12`、`test_gates` test_15/26/28 通过；未改价格、支付与免费查询 |
| M1-10 | 全站无新增意外 noindex、错误 canonical 及错误重定向 | PASS | Canonical 375/375 页与改版前一致；`meta robots` 仅 `404.html` 为 `noindex,follow`（与改版前一致）；无 `_redirects` 新增；`test_32`、`M1-SEO-Diff.md` |
| M1-11 | 五种视口完成实际测试 | PASS | 5 视口 × 10 核心页面共 50 次真实浏览器加载，横向溢出 0；见本文件第三节与 `M1-Browser-Audit.json` |
| M1-12 | 提供完整真实页面截图及前后对比 | PASS | `docs/M1/screenshots/` 15 张必需截图全部存在（见第五节），另有 15 张补充截图；`visual-review.html` 提供前后对照、五视口、导航、查询结果、四种招聘模式与变化说明 |
| M1-13 | 无明显模板化 AI 视觉、无无意义装饰、无信息重复堆砌 | **待站长与独立验收人判断**（自测未见） | 浅色白底 + 单一 teal 强调色 + 系统字体；无渐变光效/玻璃拟态/装饰插画/假评价/假徽章/虚构数字；除首屏背景极浅上下过渡外无装饰性渐变；卡片仅用于查询器、目录容器、岗位行、商品面板与信任面板 |
| M1-14 | 页面主要操作具备完整交互反馈 | PASS（自测） | 悬停/焦点/按下状态（`.btn-teal:hover`、`:focus-visible` 2px 轮廓、`.main-nav a:hover`、`.preset-btn` 悬停）、下拉 46px 可操作、预设一键出结果（内联或深链）、`More examples` 可展开 4 个预设、菜单可开可关、无滚动劫持/自动弹窗/强制登录/大面积动画；Tab 顺序 12 站：skip-link → 品牌 → 6 导航 → 3 下拉 → 提交按钮 |
| M1-15 | Windows 运行锁问题已修复 | PASS | `_pid_alive` 在 Windows 改用 `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION)` + `GetExitCodeProcess`（不发送信号，`ERROR_ACCESS_DENIED` 视为存活），POSIX 保留 `os.kill(pid, 0)`；锁相关 5 项测试通过；Windows 全套 118 Python 通过；真实周期 `lock.acquired=true`；见 `M511-Final-Fixes.md` |
| M1-16 | 招聘完整更新周期有真实执行证据 | PASS | `m1-fullcycle-01`：status=ok、659.55s、141 请求（0 个 429/403/网络错误）、发现 474 列表新增 4（均 rejected）、核验 47 → 38 verified / 6 pending / 2 expired / 1 closed、store 492、发布 38 条 / 10 雇主、质量 critical 0；见 `M511-Final-Fixes.md` 与 `data/jobs/logs/cycle-m1-fullcycle-01.json` |
| M1-17 | 全部原有及新增测试达到要求，任何失败或阻塞明确列出 | PASS（NOT TESTED 项见第六节） | Python 204 项（M1 新增 28 + data_gates 14 + test_gates 31 + playbook 7 + release 6 + jobs 118）全通过；JS 17 项全通过；checker 回归 15,606 组合通过；check_links PASS；`M1-Test-Results.json` |
| M1-18 | M1 阶段不发布生产环境 | PASS | 仅在本地 `feature/v2-homepage` 创建阶段性提交；未 push；`origin/main` 仍为 `9ba97a3`、本地 `main` 与 `v2-m0-baseline` 仍为 `ddcfc3a`；未部署、未开定时、未改域名 |

## 二、测试执行结果

| 套件 | 命令 | 数量 | 结果 | 耗时 |
|---|---|---|---|---|
| M1 首页专项（新增） | `python -B -X utf8 -m unittest tools.test_m1_homepage -v` | 28 | 28/28 PASS | 106.3s |
| 数据门禁 | `python -B -X utf8 tools/test_data_gates.py` | 14 | 14/14 OK | 6.2s |
| 站点门禁 | `python -B -X utf8 tools/test_gates.py` | 31 | 31/31 OK（15,606 组合矩阵） | 54.4s |
| Playbook 门禁 | `python -B -X utf8 tools/test_playbook_gates.py` | 7 | 7/7 OK | 0.2s |
| 发布门禁 | `python -B -X utf8 tools/test_release_gates.py` | 6 | 6/6 OK | 2.4s |
| 招聘管线 Python | `python -B -X utf8 -m unittest discover -s tools/jobs/tests -t .` | 118 | 118/118 OK | 18.0s |
| 招聘前端 JS | `node tools/jobs/tests/js_harness.js` | 17 | 17/17 pass | — |
| 链接检查 | `python -B -X utf8 tools/check_links.py` | — | PASS | — |
| 查询器回归 | `node tools/checker_regression.js … current` | 15,606 组合 | `pass=true`，失败 0 | — |
| 构建 | `python -B -X utf8 site/build.py` | — | 375 HTML / 374 URL / 14 feed；assets: checker.js、favicon.svg、nav.js、og-default.png、site.css | — |

M1 专项测试覆盖对照（指令 §十二）：唯一 H1（test_01）、主导航核心入口（test_03/04）、移动端菜单（test_05/06 + 浏览器审计）、查询器 GET 参数（test_07/08）、无 JS 路径（test_05/06 + 浏览器 `setScriptExecutionDisabled`）、职业目录全部链接（test_09）、州目录入口（test_10）、招聘 off（test_20）、sample（test_21）、live 本地验证（test_22）、数据异常（test_23/24）、官方来源入口（test_11/15）、原商品入口（test_12）、原有页面可访问性（test_35）、Canonical 一致性（test_32）、Sitemap 保护（test_31）、关键页面不出现新增 404（test_30/35）、移动端无横向溢出（浏览器审计 5 视口 × 10 页）。

## 三、浏览器实测摘要（Chrome 158 headless，CDP）

原始数据：`docs/M1/M1-Browser-Audit.json`；复现脚本：`tools/capture_m1_screenshots.py`。

### 3.1 五视口 × 10 页面横向溢出检查

页面：`/`、`/tools/checker/`、`/tools/checker/?compact=nlc&home=TX&target=CA`、`/compacts/nlc/`、`/compacts/social-work/`、`/states/california/`、`/changes/`、`/guides/california-rn-endorsement/`、`/pricing/`、`/terms/`。

| 视口 | 尺寸 | DPR / 移动 | 页面数 | `scrollWidth > innerWidth` 页面 | 结论 |
|---|---|---|---|---|---|
| desktop | 1440×900 | 1 / 否 | 10 | 0 | PASS |
| laptop | 1280×800 | 1 / 否 | 10 | 0 | PASS |
| tablet | 768×1024 | 1 / 是 | 10 | 0 | PASS |
| mobile | 390×844 | 2 / 是 | 10 | 0 | PASS |
| mobile-small | 360×800 | 2 / 是 | 10 | 0 | PASS |

首页整页高度：1440→5258px、1280→5258px、768→7125px、390→8555px、360→9051px。

### 3.2 移动端菜单

| 状态 | 实测 |
|---|---|
| 初始（390×844） | `html.has-js`；`.nav-toggle` 可见（`display:flex`）；`aria-expanded=false`；`#primary-nav` `display:none` |
| 点击打开 | `aria-expanded=true`；`aria-label="Close menu"`；面板 `display:flex`；6 个链接；焦点在 "License Checker"（`focused_in_nav=true`） |
| 按 `Escape` | `aria-expanded=false`；面板 `display:none`；焦点回到 `.nav-toggle` |
| 打开后放大到 1440px | `aria-expanded=false`；`.nav-toggle` `display:none`；导航 `display:flex` |

### 3.3 无 JavaScript 路径（`Emulation.setScriptExecutionDisabled(true)`）

`html` 保持 `no-js`；`.nav-toggle` `display:none`；`#primary-nav` `display:flex` 且 6 个链接可见；首页表单 `action="/tools/checker/"`、`method="GET"`、字段 `compact/home/target`；职业目录 6 行；H1 正常；6 个 `<details>`（FAQ 5 + More examples 1）原生可展开。说明：查询结果计算仍由既有 `checker.js` 完成，无 JS 时表单以 GET 跳转到 `/tools/checker/?compact=…&home=…&target=…`（既有行为，本轮未改变）。

### 3.4 查询器

- 深链 `/tools/checker/?compact=nlc&home=TX&target=CA`：`data-checker-ready=1`，表单回填 nlc/TX/CA，结果 `type=no`，verdict "No — California is not an NLC state"，4 条链接（rn.ca.gov 官方入口、`/compacts/nlc/california/`、`/compacts/nlc/texas/`、`/compacts/nlc/`）。
- 六个预设：`tx-ca-nursing` no、`tx-fl-nursing` yes、`ny-fl-psypact` not-yet、`tx-co-counseling` no、`ca-tx-medicine` no、`oh-fl-social-work` no，全部与预期一致。
- 预设布局：直接可见 `tx-ca-nursing`、`tx-fl-nursing`；`details.preset-more` 默认关闭、summary "More examples"、内含其余 4 个。
- 首页表单：`action=/tools/checker/`、`GET`、3 个字段；选择 NLC + TX + CA 点击 "Check pathway →" 后在首页内联出结果（URL 保持 `/`，`type=no`，verdict 同上）。
- 招聘 error 构建下同样提交：结果一致，证明招聘异常不影响查询。

### 3.5 键盘 Tab 顺序（首页桌面）

`skip-link → 品牌链接 → License Checker → Compacts → States → Updates → Guides → Pricing → 职业下拉 → 执照州下拉 → 目标州下拉 → Check pathway 按钮`（12 站，全部可见可操作）。

### 3.6 可访问性要点

- 对比度：标题 17.44:1、正文 10.67:1、次要文字 5.74:1、强调 6.37:1、页脚正文 10.89:1、页脚链接 12.47:1、错误提示 9.4:1、样例标签 7.4:1、live 标签 8.65:1（均 ≥ 4.5:1）。
- `:focus-visible` 统一轮廓；`prefers-reduced-motion` 关闭过渡；移动端菜单项与按钮 ≥44px；状态同时用文字与数字表达。

## 四、SEO、性能与招聘专项

- SEO：见 `M1-SEO-Diff.md`。要点：375 HTML / 374 URL 不变；仅首页 Title/Description/H1 变更；Sitemap `lastmod` 仅首页更新为 2026-12-18；robots/llms/feed 逐字节一致；`_headers` 仅新增 nav.js 缓存规则；canonical 与 robots 0 变更；FAQ 结构化数据与可见 5 问（招聘模式 6 问）逐条一致。
- 性能：见 `M1-Performance.md`。限速移动（4× CPU、1.6 Mbps/150ms）LCP 中位 1,380 ms（目标 ≤2.5s），CLS 0（目标 ≤0.1）；传输字节 330,169 → 365,145（+10.6%）。真实用户字段指标 NOT TESTED。
- 招聘收尾：见 `M511-Final-Fixes.md`。Windows 运行锁修复（提交 `924851d`）+ 完整周期 `m1-fullcycle-01` 真实运行。

## 五、截图清单（`docs/M1/screenshots/`）

必需 15 张（全部真实 Chrome 截图，来自本地构建服务）：

| 文件 | 尺寸 | 说明 |
|---|---|---|
| `before-desktop.png` | 1440×900 | 改版前首页首屏（基线构建） |
| `after-desktop.png` | 1440×900 | 改版后首页首屏 |
| `after-desktop-full.png` | 1440×5258 | 改版后首页整页 |
| `after-laptop.png` | 1280×800 | 笔记本视口 |
| `after-tablet.png` | 768×1024 | 平板视口 |
| `before-mobile.png` | 780×1688（390×844@2x） | 改版前手机首屏 |
| `after-mobile.png` | 780×1688（390×844@2x） | 改版后手机首屏 |
| `after-mobile-full.png` | 780×17110（390×8555@2x） | 改版后手机整页 |
| `after-mobile-small.png` | 720×1600（360×800@2x） | 小屏手机首屏 |
| `mobile-navigation.png` | 780×1688（390×844@2x） | 手机菜单展开态（Close） |
| `checker-result.png` | 1440×900 | `/tools/checker/` 深链结果 |
| `jobs-off.png` | 1440×520 | off 构建中 `#explore` 与 `#changes` 直接衔接，无招聘区块与空白 |
| `jobs-sample.png` | 1440×1057 | sample 模式三条研究样例 |
| `jobs-live-local.png` | 1440×1065 | live 模式（本地发布数据）三条已核验岗位 |
| `jobs-error.png` | 1440×373 | 招聘数据异常提示条 |

补充截图（非必需，供视觉验收参考）：`after-laptop-full.png`、`after-tablet-full.png`、`after-mobile-small-full.png`、`before-desktop-full.png`、`before-mobile-full.png`、`home-checker-result.png`、`sec-hero.png`、`sec-professions.png`、`sec-explore.png`、`sec-changes.png`、`sec-guides.png`、`sec-playbook.png`、`sec-faq.png`、`sec-trust.png`、`sec-footer.png`。

## 六、未完成 / 未实测 / 已知限制

1. 真实用户字段性能（CrUX/RUM 的 p75 LCP、INP、CLS）、生产 CDN/TLS 条件、Safari/Firefox/真机 —— **NOT TESTED**（M1 不部署生产）。
2. 生产发布后的搜索表现（排名、CTR、收录）—— **NOT TESTED**。
3. 独立 `/jobs/remote-rn/` 页面、筛选、返回状态恢复、搜索开关属于 M2，本轮未做；导航岗位入口暂指 `/#rn-examples`，不产生 404。
4. 无 JS 时查询结果不在服务端渲染（静态站既有设计），仅保留导航、目录与表单 GET 跳转路径；深链页面由 `checker.js` 自动计算。
5. 招聘 live 模式的真实公网数据依赖本地 `data/jobs/published/remote-rn.json`（`.gitignore` 忽略，不在提交内）；干净克隆中 live 构建会呈现 empty 状态，error 状态通过指向空数据目录复现（脚本 `tools/capture_m1_screenshots.py` 自动生成）。
6. 基线 dist（`.tmp/m1-baseline-dist`）为本地临时目录，不随提交分发；需要复现前后对比时按 `M1-Performance.md` 第 5 节在 `7761065` 重新构建。
7. `data/jobs/sources.json` 在运行完整周期时会被更新运行时间戳，已恢复为提交内版本，不带入 M1 提交。
8. 视觉质量是否达到"专业工具网站"标准由站长与独立验收人最终判断；本报告只声明技术项与自测事实，不自行宣称设计水准。

## 七、结论

M1.1 与 M1.2 的开发、自测、四套原站回归、招聘 118+17 测试、M1 新增 28 项测试、浏览器五视口与交互审计、15 张真实截图、视觉验收页面与全部交付文档均已完成。**当前停止在待独立验收状态，未推送、未合并 main、未部署生产。**
