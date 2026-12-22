# V2-EDITORIAL-POLISH — 温润权威编辑风美学升级（2026-12-22）

基线：`main @ 6e4f7a4b69b15d7d2b9c25ad5e7c33f1a4e20da0`；开发分支 `feature/v2-editorial-polish`。仅本地开发与提交，未 push / PR / 合流 / 部署。

零 SEO 变动：live `sitemap.xml` 374 URL、67,789 bytes，SHA-256 `620817891bcf4f7a2b7ddf9ca5594f6d156f9bd9d79180c26dca86bbdc5f33ff`，与 main 基线逐字节一致；`<title>`、meta description、`<h1>` 文案、canonical、JSON-LD 与 `/jobs/remote-rn/` noindex 均未改动。

## 1. 设计系统与页面改动

| 项目 | 结果 |
|---|---|
| 暖纸色票 | `--bg #faf9f5`、`--surface-2 #f3efe6`、`--surface #ffffff`、`--ink #0f2426`、`--ink-soft #314a4a`、`--muted #586966`、`--line #dfd9cc`、`--line-strong #c9c0ae`、`--teal #0b6b63`、`--teal-dark #084b46`、`--teal-deep #0c2527`、`--teal-wash #e4f0ec`、`--gold #c8942e`；`:root` 与 `--m1-*` / `.site-header` / `.page-home` / `.home-hero` / `.page-jobs` 统一映射 |
| 编辑字体 | 标题/H1/H2/大数字/首页与 jobs 主标题切换 `var(--font-serif)`（Newsreader），正文/UI `var(--font-sans)`（Plus Jakarta Sans），全局 `font-variant-numeric: tabular-nums` |
| 圆角收敛 | `--radius-sm 4px`、`--radius 6px`、`--radius-lg 8px`；面板/卡片/按钮/输入统一 4/6/8px（`border-radius: 6px` 92 处），仅保留 99/999px 胶囊与 50% 圆形指示点；移除大圆角塑料卡片视觉 |
| 阴影收敛 | 阴影 token 统一为低透明度炭墨层（`0 1px 2px rgba(15,36,38,.04)` 起），无 `0 24px 60px` / `0 12px 30px` 重阴影 |
| 自托管可变字体 | 2 款 WOFF2：Newsreader Latin 52,320 B（固定 `opsz=36`、保留 `wght 200–800`）、Plus Jakarta Sans Latin 21,740 B（`wght 200–800`）；合计 **74,060 B ≤ 122,880 B（120 KB）**；子集范围 `U+0020-00FF, U+2013-2026, U+2122, U+20AC, U+2212`；`OFL-NOTICE.txt` 5,866 B 含两款字体署名与 SIL OFL 1.1 全文；所有页面 `<head>` 预加载 2 条 `rel=preload as=font type=font/woff2 crossorigin`；4 条 `@font-face`（`font-display: swap` + 度量匹配回退：Newsreader Fallback `size-adjust 112% / ascent 73.5% / descent 26.5%`，Plus Jakarta Sans Fallback `118% / 103.8% / 22.2%`）；CSS/HTML 零 `fonts.googleapis.com` / `fonts.gstatic.com` |
| 渲染路径优化 | `render_shell` 在 `<head>` 起始处同步把 `no-js` 切为 `has-js`，消除移动端导航换版造成的 CLS；`checker.js` 由首屏后 `paint` PerformanceObserver + `requestIdleCallback`（900ms 超时）动态载入，不再阻塞首绘；首屏后仍正常初始化并可交互 |
| `/pricing/` 真实产物样张 | 新增 `#playbook-preview` 区块：`playbook-manual-preview.webp` 61,124 B（1004×808，Playbook Part 1 真实内页）与 `playbook-csv-preview.webp` 55,938 B（1316×580，25 路线表真实 CSV 预览），均带 `width/height/loading=lazy/decoding=async` 与描述性 alt；$39 Creem 外链、`price-action` 顺序与 25 行路线表（每行 `data-route-state` / `data-route-kind`）原样保留 |
| 信息图 SVG | `/guides/california-rn-endorsement/` 新增 `ca-rn-pathway-diagram.svg` 3,960 B（三步：CHECK COMPACT STATUS → California Is Non-Compact → BRN Endorsement Checklist）；`/method/` 新增 `verification-workflow-diagram.svg` 4,259 B（四步：Official Commission / Board Source → Verbatim Excerpt Archive → Date-Stamped Cross-Check → Public Matrix & Change Feed）；均以 `<img>` 嵌入（带宽高、lazy、async、alt），不增加 DOM `<svg>` 计数 |
| 首页 6 协议识别符号 | `compact-{nlc,psypact,counseling,social-work,pt,imlc}.svg` 325–440 B（48×48，`aria-hidden`，深青细线 + 暖金点），首页目录行 `<img class="compact-icon" 22×22 alt="">` 嵌入；compact 页仍仅保留 1 个地图 `<svg>` |
| `/jobs/remote-rn/` 桌面折叠筛选 | 桌面默认 `.jobs-filters { display: none; }`、`.jobs-filters.is-open { display: block; }`；工具栏 `grid-template-areas: "toggle search count clear sort"`，`All filters` 按钮始终可见（44px 触控高度）；保留搜索、排序、快捷胶囊；移动端 `@media (max-width: 900px)` 抽屉规则不变；复用 `remote-rn.js` 既有 `setPanel` 钩子，未改动 `remote-rn.js` |
| 构建与缓存 | `copy_static_assets()` 复制 `fonts/*.woff2 → assets/fonts/`、`images/*.webp → assets/images/`、`diagrams/*.svg → assets/diagrams/`；`build_headers()` 新增 `/assets/fonts/* → public, max-age=31536000, immutable`、`/assets/images/*` 与 `/assets/diagrams/* → public, max-age=86400`（每条路径仅 1 条 Cache-Control） |
| 只读 CI | `.github/workflows/pr-ci.yml` 在 `V2-UI-BUGFIX checks` 后紧接 `V2-EDITORIAL-POLISH checks`（`python -B -X utf8 tools/test_v2_editorial_polish.py`），共 23 个 job 步骤（其中 20 个 `run:`），`permissions: contents: read` 不变 |
| 新增单测 | `tools/test_v2_editorial_polish.py` 7 条：字体体积/预加载/`@font-face`/零外链、暖纸色票与圆角收敛、定价样张与 $39 商业路径、信息图与 compact 图标（含 `<svg>`==1）、jobs 桌面折叠与 toggle、缓存头与资产拷贝、CI 只读步骤顺序 |

## 2. 离线自动化回归

| 命令 | 结果 | 退出码 |
|---|---|---|
| `python -B -X utf8 tools/test_v2_editorial_polish.py` | 7 tests OK | 0 |
| `python -B -X utf8 tools/test_v2_ui_bugfix.py` | 8 tests OK | 0 |
| `python -B -X utf8 tools/test_v2_b01_conversion_ux.py` | 7 tests OK | 0 |
| `python -B -X utf8 tools/test_v2_a02_privacy_funnel.py` | 5 tests OK | 0 |
| `python -B -X utf8 tools/test_v2_a01_thanks_pricing.py` | 4 tests OK | 0 |
| `python -B -X utf8 tools/test_m53_jobs_seo_prep.py` | 6 tests OK | 0 |
| `python -B -X utf8 -m unittest tools.test_policy_freshness` | 11 tests OK | 0 |
| `python -B -X utf8 tools/test_data_gates.py --ci` | 14 tests OK | 0 |
| `python -B -X utf8 tools/test_playbook_gates.py` | 7 tests OK | 0 |
| `python -B -X utf8 tools/test_release_gates.py` | 6 tests OK | 0 |
| `python -B -X utf8 -m unittest discover -s tools/jobs/tests -t .` | 221 tests OK | 0 |
| `node tools/jobs/tests/js_harness.js` | 39/39 passed | 0 |
| `node tools/jobs/tests/test_m52_function.js` | 18/18 passed | 0 |
| `node tools/checker_regression.js site/static/checker.js site/dist/assets/data/checker.json ... baseline` | pass=true，15,606 组合（yes 6,522 / no 4,504 / not-yet 4,274 / same-state 306），failure_counts `{}` | 0 |
| off / sample / live 严格串行：build → production_commerce_gate → test_gates → check_links | 三模式 12 条命令全部 exit 0（test_gates 32/32 PASS，check_links PASS，commerce gate PASS） | 0 |

三模式串行完成后 `site/dist` 为 live 构建；live `sitemap.xml` 与 main 同环境构建逐字节一致（SHA-256 同上）。PyYAML 校验 `pr-ci.yml`：23 steps，`permissions: {contents: read}`。

已知既有基线问题（本分支未修改相关测试/页面，已在 main worktree 复核）：
- `tools/test_m13.py::test_09_seo_protection` 的 off 首页 FAQ 计数期望 5、实际 6（main 同样 `6 != 5`）。
- `tools/test_m1_homepage.py`（不在本次回归清单，附加复核）失败 3 项：同一 FAQ 5/6 漂移，以及全站 HTML 页数 376 vs 断言 375（历史新增 `/jobs/remote-rn/` 后的既有计数漂移）。

## 3. 真实 Chrome CDP 实测（`feature/v2-editorial-polish` live 构建）

测试服务：本地 Node 静态服务，对文本资产启用 gzip（镜像 Cloudflare Pages 线上压缩），`/api/jobs/remote-rn` 返回仓库公布的 `data/jobs/published/remote-rn.json` 夹具（仅在测试内存中刷新时间戳以保证浏览器时钟有效，不改动 `data/`）。Headless Chrome CDP 真实鼠标事件。

- 移动限速 CWV（390×844、1.6 Mbps 下 / 750 Kbps 上 / 150ms RTT、CPU 4×、禁缓存，首绘后 PerformanceObserver 观测）：
  - `/`：LCP **1,988 ms**（≤2500），CLS **0**（≤0.05），LCP 元素 `P.field-hint`
  - `/pricing/`：LCP **2,076 ms**（≤2500），CLS **0**（≤0.05），LCP 元素 `P.lead`
- 字体：`document.fonts` 中 Newsreader 与 Plus Jakarta Sans 均为 `loaded`，`document.fonts.check()` 两项 true。
- 7 页面（`/`、`/pricing/`、`/tools/checker/`、`/jobs/remote-rn/`、`/guides/california-rn-endorsement/`、`/method/`、`/compacts/nlc/`）× 6 视口（1440×900、1280×800、1024×768、768×1024、390×844、320×700）= **42 组合**：横向溢出 0，console errors 0，runtime exceptions 0，外域请求 0，本地 4xx/5xx 0。
- `/jobs/remote-rn/` 1440×900：初始 `aria-expanded="false"`、`.jobs-filters` display none、toggle 可见（"All filters"）、43 张岗位卡可见；真实鼠标点击 toggle 后 `aria-expanded="true"`、display block、`is-open` 生效；再次点击回到折叠态。
- `/pricing/` 两张 WebP 解码成功：`naturalWidth 1004 / 1316`；`/guides/` 与 `/method/` SVG 解码成功：`naturalWidth 960 / 1040`。
- 字体延迟加载后 `/tools/checker/` 仍 `data-checker-ready="1"`，真实点击 `Example: TX → FL Nursing` 预设后 `aria-pressed="true"`、结果卡显示 `type="yes"`；首页延迟载入的 `checker.js` 同样完成初始化。
- 测试结束无残留 headless Chrome 进程。

## 4. 截图（`.tmp/v2-editorial-polish/screenshots/`，未入库）

| 文件 | bytes |
|---|---:|
| `home-desktop-1440.png` | 154,359 |
| `home-mobile-390.png` | 70,974 |
| `pricing-desktop-1440.png` | 174,046 |
| `pricing-preview-1440.png` | 320,416 |
| `pricing-mobile-390.png` | 97,120 |
| `jobs-desktop-1440-collapsed.png` | 157,776 |
| `jobs-desktop-1440-expanded.png` | 163,646 |
| `jobs-mobile-390.png` | 96,307 |
| `guide-ca-rn-diagram-1440.png` | 104,373 |
| `method-diagram-1440.png` | 132,792 |
| `checker-desktop-1440.png` | 173,116 |
| `compact-nlc-1440.png` | 221,039 |

## 5. 安全边界

- 仅本地修改/新增：`site/static/site.css`、`site/build.py`、`.github/workflows/pr-ci.yml`、`site/static/fonts/*`（3 文件）、`site/static/images/*.webp`（2）、`site/static/diagrams/*.svg`（8）、`tools/test_v2_editorial_polish.py`、本文件。
- 未改动：`data/*.json`、`functions/*`、`wrangler.toml`、`deploy.yml`、`tools/jobs/*`、既有测试文件、`site/static/checker.js`、`site/static/jobs/remote-rn.js`。
- 未 push / PR / 合流 / 部署；未触碰 VPS、KV、daily_sync 或计划任务；未触碰保留未跟踪文件（`docs/CompactIndex-*.md`、`docs/youtube/`、`marketing/youtube-assets/`、`docs/backlinks/`）。
