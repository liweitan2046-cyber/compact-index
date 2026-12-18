# M4 性能与设备验收（A19）

- 生成时间：2026-12-18T15:11:11Z；分支 `feature/v2-release-candidate` HEAD `2f265d83bc55737ebb83ef21b23faa24823d76d1`；Chrome headless，桌面 1440×900、移动 390×844（DPR2，触摸仿真）。
- 方法：同一 Chrome 二进制与同一网络；每次运行前清缓存并禁用缓存，**冷缓存 3 次取中位数**；LCP/CLS/longtask 通过注入 PerformanceObserver 采集；TTFB/FCP/请求数/传输字节来自 Navigation/Resource Timing。
- 改版前（before）= 当前正式站 `https://compactindex.com` 只读实测；改版后（after）= 本地候选 `off` 构建（生产默认配置，`jobs.mode=off`）+ sample/live 招聘本地站点。本地服务无 CDN/网络 RTT，改版后 TTFB/LCP 含本机服务差异，不能直接等同生产 CDN 表现；正式上线后需在生产复测。
- 结论：🟢 实验室目标通过（移动 LCP ≤2.5s、CLS ≤0.1、招聘不阻塞查询器）；真实 INP **NOT TESTED**。

## 1. 桌面 1440×900：改版前后（中位数）

| 页面 | LCP 前 | LCP 后 | CLS 前 | CLS 后 | FCP 前 | FCP 后 | TTFB 前 | TTFB 后 | Load 前 | Load 后 | 请求 前 | 请求 后 | 后传输字节 | 后 JS 字节 | 后 CSS 字节 | 第三方请求 后 | 长任务 ms 后 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 首页 | 620 | 236 | 0 | 0 | 620 | 236 | 195 | 18 | 1339 | 1246 | 8 | 7 | 400026 | 47821 | 111839 | 1 | 0 |
| 查询器 | 436 | 148 | 0 | 0 | 436 | 148 | 202 | 6 | 1327 | 1094 | 8 | 7 | 392179 | 47821 | 111839 | 1 | 0 |
| NLC 概览 | 808 | 112 | 0 | 0 | 808 | 112 | 150 | 7 | 1321 | 1114 | 8 | 7 | 480379 | 47821 | 111839 | 1 | 0 |
| NLC 典型州详情 TX | 356 | 52 | 0 | 0 | 356 | 52 | 155 | 6 | 1763 | 1720 | 6 | 5 | 131449 | 1859 | 111839 | 1 | 0 |
| 51 州综合 | 324 | 84 | 0 | 0 | 324 | 84 | 142 | 8 | 965 | 1116 | 6 | 5 | 143219 | 1859 | 111839 | 1 | 0 |
| 加州指南 | 316 | 64 | 0 | 0 | 316 | 64 | 142 | 6 | 1492 | 1092 | 6 | 5 | 135787 | 1859 | 111839 | 1 | 0 |
| 商品页 | 392 | 56 | 0 | 0 | 392 | 56 | 188 | 5 | 1324 | 1182 | 6 | 5 | 148015 | 1859 | 111839 | 1 | 0 |

## 2. 移动 390×844：改版前后（中位数）

| 页面 | LCP 前 | LCP 后 | CLS 前 | CLS 后 | FCP 前 | FCP 后 | TTFB 前 | TTFB 后 | 请求 前 | 请求 后 | 后传输字节 | 后 JS 字节 | 后 CSS 字节 | 长任务 ms 后 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 首页（移动 390×844） | 452 | 112 | 0 | 0 | 452 | 112 | 210 | 8 | 8 | 7 | 400026 | 47821 | 111839 | 0 |
| NLC 州详情 TX（移动） | 336 | 60 | 0 | 0 | 336 | 60 | 138 | 6 | 6 | 5 | 131449 | 1859 | 111839 | 0 |

## 3. 招聘模式本地测量（sample / live；中位数）

| 页面 | 视口 | LCP | CLS | FCP | TTFB | DCL | Load | 请求 | 传输字节 | JS 字节 | 第三方请求 | 长任务 ms |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 招聘页 sample | desktop | 56 | 0.043 | 56 | 6 | 46 | 1088 | 6 | 213524 | 78682 | 1 | 0 |
| 招聘页 sample | mobile | 44 | 0 | 44 | 6 | 45 | 1136 | 6 | 213524 | 78682 | 1 | 0 |
| 招聘页 live | desktop | 64 | 0 | 64 | 9 | 44 | 1123 | 8 | 293328 | 90382 | 1 | 0 |
| 招聘页 live | mobile | 44 | 0 | 44 | 7 | 46 | 1109 | 8 | 293328 | 90382 | 1 | 0 |
| 首页 live 入口 | desktop | 72 | 0 | 72 | 6 | 50 | 1089 | 10 | 504371 | 74626 | 1 | 0 |
| 首页 live 入口 | mobile | 132 | 0 | 132 | 11 | 75 | 1218 | 10 | 504371 | 74626 | 1 | 0 |
| 查询器 sample | desktop | 116 | 0 | 116 | 7 | 82 | 1136 | 7 | 392472 | 47821 | 1 | 0 |

- 招聘加载不阻塞查询器：off 查询器 DCL 130 ms vs sample 查询器 DCL 82 ms（-48 ms，阈值 500ms 内）；live 首页/查询器只发起同源 `/api/jobs/remote-rn` 请求，不阻塞表单渲染。
- 违规目标检查：移动 after 页面 LCP 全部 ≤2500ms、CLS 全部 ≤0.1；third-party 请求仅 1 个，为 M0 既有的 Findly 归属徽标图片（`https://findly.tools/badges/findly-tools-badge-light.svg`，按要求保留，不新增加载脚本/追踪；改版前生产为 2 = Cloudflare Web Analytics + Findly 徽标）。详见门禁 `A19` 行。

## 6. 本轮发现并修复的性能缺陷

- **发现**：首轮 A19 测量中，桌面 1440×900 `live` 招聘页（`/jobs/remote-rn/`）CLS = **0.364**（> 0.1），其余页面为 0–0.043。原因：live 模式初始仅显示 `Checking current listings…` 状态框，`.rn-job-list:empty { display: none }` 不占高度，首屏拿到 38 条岗位卡片后整块列表插入，把下方 “How these listings are checked” 与页脚推入视口产生大幅布局偏移（桌面 900px 高度下这些区块原本已进入视口）。
- **修复（两轮）**：① 首版在 `remote-rn.js` boot 时用 JS 给 `.jobs-browser` 加 `is-live-loading`，CSS `.jobs-browser.is-live-loading .rn-job-list { display: grid; min-height: calc(100vh - 48px); }` 预留首屏剩余高度；复测 CLS 降至 **0.251**（仍 >0.1）——因为脚本在首次绘制后才加类，预留空间这一动作本身把已绘制的 “How these listings are checked” 与页脚（当时在视口内 y≈387/717）推走。② 最终版由 `site/build.py` 在 live 模式静态输出 `class="jobs-browser is-live-loading"`，使空间在**首次绘制前**就已预留（下方区块从一开始就在视口之外）；`remote-rn.js` 在首次 `renderList()` 或任何非 loading 的 `showState()`（空/错误/超时/降级）时移除该类；`site.css` 增加 `@media (scripting: none)` 回退，无 JS 时不预留空白，保留 noscript 提示。无 JS 时行为与原静态回退一致。
- **复测**：重建 off/sample/live 三模式预览后重跑全部门禁。修复后桌面 `live` 招聘页 CLS = **0**，桌面 after 最大 CLS = 0.043，移动 after 最大 CLS = 0；`node tools/test_m2_jobs_js.js`、`test_m2_timeout_js.js` 均退出 0，27 项浏览器检查与全站审计重跑通过。影响文件：`site/build.py`（仅 live 招聘页 section 类名）、`site/static/site.css`、`site/static/jobs/remote-rn.js`（不涉及数据、接口或政策逻辑）。

## 4. M0 归档参考（2026-12-17 生产基线，独立采集）

| 视口 | URL | LCP 中位数 ms | CLS 中位数 | TTFB 中位数 ms |
|---|---|---|---|---|
| desktop | https://compactindex.com/ | 1540 | 0 | 544 |
| desktop | https://compactindex.com/tools/checker/ | 5060 | 0 | 2858.9 |
| mobile | https://compactindex.com/ | 5908 | 0 | 5475.1 |
| mobile | https://compactindex.com/tools/checker/ | 912 | 0 | 450.4 |

## 5. 指标口径与限制

- 传输字节使用 Resource Timing `encodedBodySize`（跨源资源无 TAO 时仍可用）；第三方请求=非同源资源，after 页面仅 Findly 归属徽标 1 项（生产改版前另有 Cloudflare Web Analytics，共 2 项）；页面无任何第三方 `<script>`。
- 长任务为浏览器 `longtask` 观察总和；真实主线程阻塞/TBT 与真实用户 INP 需生产 RUM，**本轮未测（NOT TESTED）**。
- 生产 CDN 边缘缓存、HTTP/2、Cloudflare 压缩与本地静态服务器不同；本轮结论用于“改版前后同设备同浏览器相对变化”与本地目标筛查，不能替代上线后生产 Lighthouse/RUM。
- 本地 `jobs` 页面 live 模式会请求本地 API；sample 无网络请求。
