# M1 性能测试记录（改版前 vs 改版后）

日期：2026-12-18
脚本：`tools/capture_m1_screenshots.py`（Chrome DevTools Protocol；原始逐次数据见 `docs/M1/M1-Browser-Audit.json` 的 `perf_*` 字段）
被测页面：首页 `/`（默认构建，招聘模式 `off`）

## 1. 测试条件

| 项目 | 设置 |
|---|---|
| 浏览器 | Google Chrome 158.0.8127.37，`--headless=new`，CDP `Emulation.setDeviceMetricsOverride` |
| 服务 | 本地 `127.0.0.1` 静态 HTTP 服务（`http.server`，无 TLS / 无 CDN / 无 HTTP/2），基线 `.tmp/m1-baseline-dist` 与改版 `site/dist` 用同一服务脚本 |
| 缓存 | `Network.setCacheDisabled(true)`（每次均为冷加载） |
| 采样 | 每个条件连续 3 次冷加载，取中位数；等待 `readyState=complete` 后 1.5s 读取 `PerformanceObserver` 缓冲的 LCP、CLS、FCP |
| 桌面视口 | 1440 × 900，DPR 1，非移动 |
| 移动视口 | 390 × 844，DPR 2，`mobile=true`（触屏模拟） |
| 限速条件（throttled） | CPU 4× 降速（`Emulation.setCPUThrottlingRate(4)`）+ 下行 1.6 Mbps / 上行 750 kbps / RTT 150 ms（`Network.emulateNetworkConditions`，cellular4g） |
| 指标口径 | LCP = 最大内容绘制（`largest-contentful-paint`）；CLS = 非用户输入 `layout-shift` 累计；FCP = `first-contentful-paint`；字节数 = 导航 + 子资源 `transferSize` 合计 |

## 2. 结果（中位数，3 次）

### 2.1 无限速（本地回环，冷缓存）

| 指标 | 桌面 改版前 | 桌面 改版后 | 移动 改版前 | 移动 改版后 |
|---|---|---|---|---|
| LCP | 320.0 ms | **100.0 ms** | 152.0 ms | **84.0 ms** |
| LCP 元素 | `h1` | `h1` | `p` | `h1` |
| FCP | 320.0 ms | 100.0 ms | 152.0 ms | 84.0 ms |
| CLS | 0 | **0** | 0 | **0** |
| DOMContentLoaded | 328 ms | 70 ms | 95 ms | 62 ms |
| load | 1,332 ms | 1,242 ms | 1,238 ms | 1,174 ms |
| 传输字节 | 330,169 | 365,145 | 330,169 | 365,145 |
| 子资源数 | 4 | 5 | 4 | 5 |

### 2.2 限速（4× CPU + 1.6 Mbps / 150 ms RTT，冷缓存）

| 指标 | 桌面 改版前 | 桌面 改版后 | 移动 改版前 | 移动 改版后 |
|---|---|---|---|---|
| LCP | 1,204.0 ms | **1,376.0 ms** | 1,336.0 ms | **1,380.0 ms** |
| FCP | 1,204.0 ms | 1,376.0 ms | 1,336.0 ms | 1,380.0 ms |
| CLS | 0 | **0** | 0 | **0** |
| DOMContentLoaded | 1,125 ms | 1,386 ms | 1,267 ms | 1,372 ms |
| load | 2,338 ms | 2,260 ms | 2,362 ms | 2,727 ms |

移动限速改版后 3 次 LCP：1,308 / 1,380 / 3,704 ms（第 3 次为单次网络抖动，其 `transferSize` 仅记录到 164,661 字节，资源计时未完整；中位数取 1,380 ms）。桌面限速改版后 3 次：1,412 / 1,284 / 1,376 ms。

### 2.3 目标对照

| 目标（指令 §十一） | 结果 | 判定 |
|---|---|---|
| 移动实验室 LCP ≤ 2.5 s | 限速移动中位 1.380 s（无限速 0.084 s） | PASS（本地实验条件） |
| CLS ≤ 0.1 | 所有条件与视口均为 0 | PASS |
| 不引入影响首屏查询器的招聘数据阻塞 | 招聘区块为构建期静态渲染，首页无任何招聘接口请求；live/off/sample 三种构建的 LCP 均由 `h1` 触发，首页仅加载 `nav.js`（defer，1.9 KB）与既有 `checker.js` | PASS |
| 避免不必要第三方脚本 | 首页外部主机仍为 compactindex.com、twelve.tools、findly.tools（后两者仅页脚链接/徽章图片）；无第三方脚本、无 Webfont | PASS |
| 图片与地图加载策略 | 首页无地图与内容图片（仅页脚 Findly 徽章，28px 高，`<img>` 无 lazy 但位于页脚底部且不阻塞 LCP）；无 `loading=lazy` 造成的 CLS | PASS |
| 字体加载不引起布局变化 | 不加载 Webfont，使用系统字体栈；CLS 0 | PASS |

## 3. 资源体积变化

| 资源 | 改版前 | 改版后 | 变化 | gzip 前 → 后 |
|---|---|---|---|---|
| `index.html` | 30,206 | 39,681 | +9,475 | 6,512 → 7,974 |
| `assets/site.css` | 65,203 | 88,545 | +23,342 | 12,316 → 16,211 |
| `assets/nav.js` | — | 1,859 | 新增 | — → 719 |
| `assets/checker.js` | 33,376 | 33,376 | 0 | 未变 |
| `assets/data/checker.json` | 200,184 | 200,184 | 0 | 未变 |
| `assets/favicon.svg` / `og-default.png` | 558 / 123,850 | 558 / 123,850 | 0 | 未变 |
| `_headers` | 440 | 494 | +54 | — |

传输字节 +34,976（+10.6%），主要来自 CSS 新增 23 KB（未压缩）与首页 HTML 新增 9.5 KB；`checker.json`（200 KB）为既有首屏查询数据，未变化。限速条件下新增的 ~35 KB 使 LCP 增加约 44–172 ms，仍在 2.5 s 目标内。

## 4. 未实测项（NOT TESTED）

以下项目在本轮环境无法真实测量，未编造：

- 真实用户字段数据（CrUX / RUM 的 p75 LCP、INP、CLS）—— **NOT TESTED**（M1 不发布生产）。
- 生产 CDN / HTTP2 / TLS 条件下的加载表现 —— **NOT TESTED**。
- Safari、Firefox、真实 iOS / Android 设备 —— **NOT TESTED**。
- 真实 4G/5G 移动网络波动下的长尾分布（仅本地限速模拟 3 次）—— **NOT TESTED**。
- 交互延迟 INP（仅记录 CLS/LCP/FCP）—— **NOT TESTED**。
- 生产 Search Console Core Web Vitals 报告 —— **NOT TESTED**。

## 5. 复现命令

```bash
python -B -X utf8 site/build.py                       # 默认 off 构建 → site/dist
python -B -X utf8 tools/capture_m1_screenshots.py     # 重新截图 + 浏览器审计 + 性能采样
# 结果写入 docs/M1/M1-Browser-Audit.json 的 perf_before_* / perf_after_* 字段
```

基线 `.tmp/m1-baseline-dist` 为本地临时目录（`.tmp/` 已被 `.gitignore` 忽略），如需复现性能对比，可在合并提交 `7761065` 上执行 `python site/build.py` 后复制 `site/dist` 到 `.tmp/m1-baseline-dist`。
