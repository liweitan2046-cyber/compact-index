# M2 招聘数据一致性与异常处理说明

- 分支：`feature/v2-remote-rn-jobs`（基线 `e8dfaf2`）
- 范围：`/jobs/remote-rn/` 与首页 live 区块共用的同源接口、读时核验、请求超时、动态撤下、缓存、模式开关与生产依赖
- 相关文件：`site/build.py`、`site/static/jobs/remote-rn.js`、`site/static/jobs/jobs-validity.js`、`site/static/home-jobs.js`、`site/static/jobs/jobs.js`、`tools/jobs/public_api.py`、`tools/jobs/publish.py`、`tools/serve_m13.py`、`tools/test_m2.py`、`tools/test_m2_timeout_js.js`、`tools/capture_m2.py`

## 1. 同源架构（无第二套规则）

```
data/jobs/store/jobs.json ──┐
data/jobs/published/*      ──┼─► public_api.public_response(now)（读时核验）
data/jobs/published/revocations.json ─┘        │
                                              ▼
                       GET /api/jobs/remote-rn（同源 JSON，动态 max-age + must-revalidate）
                                              │
                  ┌───────────────────────────┴───────────────────────────┐
                  ▼                                                       ▼
   首页 home-jobs.js（live 区块，3 条）                /jobs/remote-rn/ remote-rn.js（38 条列表 + 筛选）
                  └──────────────► jobs-validity.js（共享核验/超时核心）◄──────┘
```

- **接口**：首页与独立页均请求同源 `/api/jobs/remote-rn`（`data-jobs-api` / `data-jobs-api` 常量），不请求第三方域名、不内嵌岗位数据（live 静态 HTML 无任何岗位名称/数量/申请入口）。
- **读时核验**：`public_api.public_response()` 每次请求读取最新 store 与撤销账本，计算 `effective_status`（仅 `verified` 可公开）、`valid_until = min(last_verified_at + 48h, expires_at)`、主机白名单与字段合规，按 30 项 `public_fields` 重投影；异常返回 503 `status=unavailable` + `no-store`。
- **共享核心**：`site/static/jobs/jobs-validity.js` 提供 `isJobCurrentlyValid`、`validJobs`、`nearestExpiry`、`fetchPayload`；`home-jobs.js`、`jobs.js`、`remote-rn.js` 全部调用同一核心，无裸 `fetch(`（`test_m2.test_13` 断言）。
- **同源一致性**：首页与列表显示同一批读时岗位；浏览器实测首页 3 条 ID 全部属于列表 38 条（`homepage_live_jobs.subsetOfLivePage=true`），两处 `api` 属性一致、超时值一致（10000ms）。

## 2. 请求超时与异常恢复（P0 修复）

### 2.1 统一请求逻辑（`fetchPayload`）

- 使用 `AbortController`；超时默认 10s，来自 `data/jobs/config.json` 的 `frontend_timeout_ms`（页面 `data-jobs-timeout-ms` / `data-jobs-config.timeoutMs`，`COMPACT_JOBS_TIMEOUT_MS` 可覆盖）。
- 超时计时覆盖**响应头与响应正文解析**（`response.json()` 同样受 abort 信号保护，T10 的 `bodyHang` 场景验证）。
- 错误类型区分：`timeout`（Abort 或超时）、`not_found`（404）、`http`（其他非 2xx，如 500）、`invalid`（无效 JSON/结构异常）、`network`（断网/连接失败）。
- 无论成功、失败还是超时都释放 in-flight 标志；下轮刷新/`online`/`focus`/`visibilitychange` 可重新发起请求；不自动无限重试，超时/不可用状态提供 `Retry` 按钮。
- 请求序号（`requestSeq`）保护：迟到的旧响应不能覆盖较新的结果（T07/T07b）。
- 修复浏览器定时器 "Illegal invocation"：`timerFns()` 以包装函数调用 `root.setTimeout/clearTimeout`，`fetch` 以 `f.call(root, api, init)` 调用。

### 2.2 状态与行为

| 情况 | 页面行为 | 证据 |
|---|---|---|
| 正常 200 `ok` | 渲染有效岗位；计数/摘要/chips 更新 | 浏览器 live 38 卡；T01 |
| 挂起 >10s | `state=timeout`、0 卡、文案「The listings feed did not respond in time.」+「We could not confirm current openings within 10 seconds. No cached or expired postings are shown.」 | T02/T04；浏览器 `request_timeout`（9.3s 观测、服务器 1 次请求），`request-timeout.png` |
| 超时后重试/刷新/网络恢复 | 重新请求并恢复；成功前不保留旧岗位 | T03/T05/T06；`request_timeout_retry`（38 卡、服务器 2 次请求）；`network_recovered` |
| 404 | `state=unavailable`、「Live job listings are not available in this build.」 | T10；`remote-rn.js` |
| 500/503/degraded | `state=unavailable`，按原因显示「We couldn't refresh these listings.」/「Job listings are temporarily degraded.」 | 浏览器 `api_503`，`network-error.png` |
| 无效 JSON/结构异常 | `state=unavailable`、「The listings feed returned unexpected data.」 | T10；浏览器 `js_blocked_core` |
| 离线 | `state=unavailable`、「We couldn't reach the listings feed.」；`online` 恢复 | `network_offline`（0 卡）→ `network_recovered`（38 卡）；`network-error-offline.png` |
| 核心/脚本加载失败 | fail-safe：0 卡、不显示未确认岗位；`remote-rn.js` 缺失时静态加载提示保持隐藏、列表为空；`jobs-validity.js` 缺失时 `state=unavailable` | 浏览器 `js_blocked_remote_rn`、`js_blocked_core`；T09 |
| 失败时清空旧数据 | `fetchJobs` 在 invalid/degraded/unavailable/catch 分支均置 `dataReady=false; jobs=[]; lastPayload=null` 后再显示状态，不用旧岗位填补空态 | `test_m2.test_14`、`test_m2_jobs_js` R16、浏览器 `api_503`/`network_offline` 均 0 卡 |

## 3. 动态撤下

| 触发 | 机制 | 实测 |
|---|---|---|
| 48 小时未复核 | 读时 `valid_until = min(last_verified_at + 48h, expires_at)`；客户端 `isJobCurrentlyValid` 以浏览器时钟复核；`nearestExpiry` 设定时器在到期点本地撤下 | 浏览器 `open_page_expiry`：夹具有效期约 12s 后到期，38 → 0 卡、`state=empty`、10.83s 观测、API 仅 1 次请求（`expiry-removed.png`）；`test_m2.test_11`（49h 后 empty）；`test_m13_home_js` H03 |
| 雇主提前截止 | 同上，`expires_at` 早于 48h 时取较早者 | `test_m2.test_11`、`js_harness` J13 |
| 雇主关闭岗位 | store 置 `closed` 后，下次读时/刷新不再返回；`online`/`focus`/`visibilitychange`/5 分钟定时器触发刷新 | 浏览器 `official_close_refresh`：关闭 `uhg:104451018096` 后 `online` → 38→37 卡、该岗位消失；`test_m2.test_12` |
| 人工撤销 | `revocations.json` 账本在读时过滤 | M5.1.1 既有机制；`test_m2.test_12` 复用 |
| 历史回滚 | 回滚后经当前 store 过滤，已关闭岗位不复活 | `test_m2.test_12`（rollback 目标 38 → 实际仍 37） |
| 周期刷新 | `setInterval` 每 `data-jobs-refresh-minutes`（生产 5 分钟）；测试夹具改为 `0.05`（3s）验证 | 浏览器 `interval_refresh_fixture`：4.2s 后 API 请求 1→2，卡片保持 38；生产 HTML 属性仍为 `data-jobs-refresh-minutes="5"`（`test_m2.test_05/06`） |
| 页面重新可见/返回/聚焦 | `visibilitychange(visible)`、`focus`、`pageshow(persisted)` 先本地核验再刷新 | `test_m13_home_js` H09/H10/H17、`js_harness` J09/J15/J16；浏览器 `view_restore_after_return` |
| 离开页面 | `pagehide` 清除到期定时器并保存视图 | `test_m2.test_14` |

## 4. 缓存策略

| 资源 | 策略 |
|---|---|
| `/api/jobs/remote-rn` | 运行时 `Cache-Control: public, max-age=<剩余秒数，≤30>, must-revalidate`（随剩余有效期缩短，≤2s 时 0）；异常 `no-store`；客户端 `fetch` 使用 `cache: "no-store"`、`credentials: "omit"` |
| `/jobs/remote-rn/` | `_headers`：`Cache-Control: public, max-age=0, must-revalidate` + `X-Robots-Tag: noindex, follow` |
| `/assets/remote-rn.js` | `_headers`：`Cache-Control: public, max-age=3600` |
| `/assets/jobs-validity.js` | 既有规则 `Cache-Control: public, max-age=3600` |

页面任何渲染前都用浏览器时钟复核 `valid_until` 与 `last_verified_at + 48h`，过期缓存数据不会展示；`test_m2.test_04` 校验 `_headers`，`test_m2.test_14` 校验客户端无 localStorage（仅 `sessionStorage` 保存筛选/滚动视图）。

## 5. 三种模式

| 模式 | 静态 HTML | 脚本 | 网络请求 | 数据来源 | 入口 |
|---|---|---|---|---|---|
| `off`（生产默认） | 不产出 `/jobs/remote-rn/`（该路径 404）；首页无招聘区块；导航/页脚无岗位入口 | 无招聘脚本 | 0 | — | 无 |
| `sample` | 3 条静态研究示例卡片（可无 JS 阅读），嵌入 `data-jobs-data` JSON；摘要标注「3 research examples from 3 employers · Checked December 18, 2026. Historical research examples, not live openings.」；无 `Open now/Currently hiring` 措辞 | 仅 `remote-rn.js` | 0 次 API | `data/jobs/samples.json` | 导航/页脚/首页入口指向 `/jobs/remote-rn/` |
| `live` | 无岗位数据；容器带 `data-jobs-api="/api/jobs/remote-rn" data-jobs-ttl-hours="48" data-jobs-refresh-minutes="5" data-jobs-timeout-ms="10000"`；noscript 说明；隐藏的 loading 状态容器 | `jobs-validity.js` + `remote-rn.js` | 1 次 `/api/jobs/remote-rn` | 同源读时接口（真实 38 条） | 同上；首页同源读取 3 条 |

模式由 `COMPACT_JOBS_MODE` 环境变量或 `data/site.json` 的 `jobs.mode` 决定（非法值回退 `off`，`examples` 别名 `sample`）。构建计数：off 375 HTML / 374 sitemap URL；sample/live 376 HTML / 374 URL（`jobs page 1`）。

## 6. 首页与列表一致性

| 检查 | 结果 |
|---|---|
| 同一接口/同一核心/同一超时 | `test_m2.test_13`、T08；浏览器两处 `data-jobs-api` 与超时值一致 |
| 首页岗位是列表子集 | `homepage_live_jobs.subsetOfLivePage=true`（3 条 ID 均在 38 条内） |
| 首页样本/列表样本同一数据 | sample 模式两处均来自 `data/jobs/samples.json`；首页显示 3 条 dated examples |
| 首页入口指向唯一新路径 | 首屏 `home-rn-link` 与 `#rn-examples` 链接均 `/jobs/remote-rn/`（`test_m2.test_08`、浏览器 `homepage_live_jobs.link`） |
| 首页脚本阻断 | 阻断 `home-jobs.js`：0 行岗位，无未确认内容（`homepage_js_blocked`） |
| 关闭/到期同步 | 两处共用读时接口与客户端时钟核验；关闭/到期后刷新均消失 |

## 7. 本地验证夹具与生产依赖

本地验证使用 `tools/serve_m13.py`（`127.0.0.1` 上同时提供静态站点与真实 `public_api.public_response` 接口；支持 `--mode normal|empty|error` 与固定时钟）及 `tools/capture_m2.py` 生成的测试夹具（位于 `.tmp/m2-fixtures`，不入库、不修改真实数据）：

| 夹具 | 用途 | 与生产差异 |
|---|---|---|
| `live-fast` | 复制 live 构建，仅把 `data-jobs-refresh-minutes` 改为 `0.05`（3s），验证周期刷新 1→2 次请求 | 仅测试；生产 HTML 保持 5 分钟 |
| `expiry` | 复制 `data/jobs`，把 verified 记录有效期平移到加载后约 12s，验证页面打开期间到期撤下 | 仅测试；真实数据 48h |
| `closed` | 复制 `data/jobs`，加载后把 `uhg:104451018096` 置 closed，验证 `online` 刷新撤下 | 仅测试 |
| `slow` | 本地 handler 对首个 `/api/jobs/remote-rn` 请求 sleep 13s，验证真实 10s 超时 | 仅测试；生产超时 10s |
| `error` / `empty` | 服务器 `--mode error`（503）与 `--mode empty`（空供给） | 模拟接口异常/空库存 |

**生产依赖（未完成，生产保持 off）**：

1. 生产托管为 Cloudflare Pages 纯静态部署，无法在请求时运行读时核验；需 M5.2 提供 Cloudflare Pages Functions / Workers（或等价同源运行时）挂载 `/api/jobs/remote-rn`，读取与构建产物一致的 store/撤销账本/快照并返回同一 JSON 契约、错误语义与动态 `Cache-Control`。
2. 生产切换前的预发布验证（真实函数路由、缓存边界、旧 374 URL、查询器、`$39` 流程）与回滚演练。
3. `data/site.json` 的 `jobs.mode` 仍为 `off`；本轮未启用生产招聘服务、未启用生产定时、未部署、未推送。
