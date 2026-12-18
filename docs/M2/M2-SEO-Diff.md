# M2 SEO 与既有资产保护差异说明

- 分支：`feature/v2-remote-rn-jobs`（基线 `e8dfaf2`，即已独立验收的 M1）
- 对比方法：`git archive e8dfaf2` 导出到 `.tmp/m2-seo/base-src`，以 `COMPACT_JOBS_MODE=off` 构建基线到 `.tmp/m2-seo/base-dist`；当前工作区分别以 `off` / `sample` / `live` 构建到 `.tmp/m2-seo/{off,sample,live}`；逐文件 SHA-256 对比（另识别 CRLF↔LF 归一后一致的仅换行差异）。

## 1. 构建产物差异总览

| 项 | 基线 e8dfaf2（off） | 当前 off（生产默认） | 当前 sample | 当前 live |
|---|---|---|---|---|
| 文件总数 | 394 | 395（+1） | 396（+2） | 396（+2） |
| HTML 页面数 | 375 | 375 | 376（+1） | 376（+1） |
| Sitemap URL 数 | 374 | 374 | 374 | 374 |
| 新增文件 | — | `assets/remote-rn.js` | `assets/remote-rn.js`、`jobs/remote-rn/index.html` | 同 sample |
| 删除文件 | — | 无 | 无 | 无 |
| 既有 HTML 变化 | — | **0 个** | 375 个：374 个仅导航/页脚各 1 行变化 + 首页新增招聘区块与第 6 条 FAQ | 375 个：374 个仅导航/页脚各 1 行变化 + 首页新增招聘区块（live 容器）与第 6 条 FAQ |
| 非 HTML 实质变化 | — | `_headers`、`assets/home-jobs.js`、`assets/jobs-validity.js`、`assets/site.css` | 同 off | 同 off |
| 仅换行差异（CRLF↔LF） | — | `assets/favicon.svg`、`assets/nav.js` | 同 off | 同 off |
| 其余文件 | — | 逐字节一致 | 逐字节一致 | 逐字节一致 |

说明：

- **生产默认 off**：375 个既有 HTML 页面逐字节不变（含首页、查询页、政策页、定价页、条款页、404 等）；仅新增静态脚本 `remote-rn.js`、`_headers` 追加两条规则、以及 M1 既有脚本 `home-jobs.js`/`jobs-validity.js` 与 `site.css` 的 M2 改动。`/jobs/remote-rn/` 在 off 模式不生成（该路径 404）。
- **sample / live**：374 个既有页面每页仅 3 行差异（导航新增 1 个岗位入口链接、页脚新增 1 行岗位链接；脚本实测 374/374 页均为该模式，无其他差异）；首页额外新增 `#rn-examples` 招聘区块与第 6 条 FAQ「What do the remote RN job labels mean?」（可见 FAQ 与 JSON-LD FAQPage 同步，`details` 6→7）。首页 Title/Description/H1/Canonical 不变。

## 2. Sitemap 与索引规则

| 项 | 基线 | 当前（off/sample/live） | 结论 |
|---|---|---|---|
| Sitemap URL 数 | 374 | 374 / 374 / 374 | 不变 |
| URL 集合与顺序 | 374 | 完全一致 | 不变 |
| `sitemap.xml` 字节 | — | 三模式逐字节一致 | 不变（lastmod 差异 0） |
| `/jobs/remote-rn/` 是否在 sitemap | 不存在 | 三模式均不包含 | 按设计排除 |
| `robots.txt` | — | 逐字节一致，不含 `/jobs` 禁止规则 | 可抓取但 noindex |
| `llms.txt` | — | 逐字节一致 | 不变 |
| `changes/feed.xml`（政策 Atom） | — | 逐字节一致，无岗位条目 | 不变 |
| 新增可索引页面 | — | 0 | 唯一新路径为 `noindex,follow` |

## 3. 新页面 `/jobs/remote-rn/` SEO 元数据（sample/live）

| 字段 | 值 |
|---|---|
| `<title>` | `Remote RN Job Requirements: License, Shifts & Experience \| Compact Index` |
| `<meta name="description">` | `Compare remote RN job requirements before you apply: compact license wording, residency limits, work time zones, weekend schedules and experience, with links to the employer's official posting.` |
| `<meta name="robots">` | `noindex,follow` |
| `<link rel="canonical">` | `https://compactindex.com/jobs/remote-rn/`（自指） |
| `<h1>`（唯一） | `Remote RN Job Requirements` |
| 副标题 | `Compare license requirements, residency restrictions and schedules before you apply.` |
| 可见面包屑 | Home → Remote RN Job Requirements |
| JSON-LD `@graph` | `Organization`、`WebSite`、`BreadcrumbList`（Home → Remote RN Job Requirements）、`CollectionPage`（非 `JobPosting`） |
| `JobPosting` | 页面与全站均无 |
| 独立岗位详情 URL | 无（详情在列表内展开） |
| `/jobs/` 空目录页 | 无（`/jobs/` 下仅 `remote-rn/index.html`） |
| 批量州筛选 SEO 页 / 可索引搜索参数页 | 无（筛选参数仅前端 `history` 状态，页面 canonical 自指，robots noindex） |
| 页面脚本 | sample：`nav.js`、`remote-rn.js`；live：`nav.js`、`jobs-validity.js`、`remote-rn.js` |

## 4. 响应头（`_headers`）

相对基线仅追加两条规则，其余逐字节不变：

```
/assets/remote-rn.js
  Cache-Control: public, max-age=3600

/jobs/remote-rn/
  Cache-Control: public, max-age=0, must-revalidate
  X-Robots-Tag: noindex, follow
```

`/api/jobs/remote-rn` 的动态缓存头由运行时接口返回（M5.1.1 `public_api.cache_control_for`），不属于静态 `_headers`。

## 5. 首页差异（sample / live）

| 项 | 基线 | 当前 off | 当前 sample | 当前 live |
|---|---|---|---|---|
| Title / Description / Canonical / H1 | 不变 | 不变 | 不变 | 不变 |
| 首屏入口 | 无岗位入口 | 无 | 新增 `home-rn-entry`：「Compare example RN job requirements →」 | 新增 `home-rn-entry`：「Explore remote RN jobs →」 |
| `#rn-examples` 区块 | 无 | 无 | 静态 3 条 dated research examples + 「Compare example RN job requirements →」 | live 容器（同源 API、3 条、超时 10000ms、5 分钟刷新、48h）+ 「Compare all remote RN roles →」 |
| FAQ | 5 问（JSON-LD 与可见一致） | 5 问不变 | 6 问（新增「What do the remote RN job labels mean?」，JSON-LD 同步） | 6 问（同 sample） |
| 招聘脚本 | 无 | 无 | 无 | `jobs-validity.js`、`home-jobs.js` |
| `JobPosting` | 无 | 无 | 无 | 无 |

## 6. 业务与资产保护核对

| 保护项 | 核对结果 |
|---|---|
| 374 个既有 Sitemap 地址 | 三模式集合/顺序/字节完全一致，lastmod 差异 0 |
| 职业查询逻辑与 15,606 组合 | `test_gates` CHECKER_MATRIX：no 4504 / not-yet 4274 / same_state 306 / yes 6522；`checker_regression.js` exit 0、failure_counts 空；`checker.js` 与 `checker.json` 字节未变（off 构建 `assets/data/checker.json` 与基线一致） |
| 全部州与协议数据导出 | `assets/data/*`、`dataset/`、`compacts/` 等非 HTML 文件逐字节一致 |
| 查询页 `/tools/checker/` | off 构建逐字节不变；sample/live 仅导航/页脚新增岗位链接 1 行（GET 协议、字段名、判定逻辑不变） |
| Playbook `$39` 与购买路径 | `pricing`、`terms` 等页面正文不变（off 逐字节一致；sample/live 仅导航/页脚行）；`test_m2.test_17` 断言 `$39` 存在、无独立 `$19` 价格 |
| 官方依据与来源归属 | 各协议/州页正文逐字节一致（off）；sample/live 仅导航/页脚行 |
| 政策 Atom Feed | `changes/feed.xml` 逐字节一致，无岗位条目 |
| Twelve Tools 与 Findly 外链 | 保留（off 逐字节一致；sample/live 仅导航/页脚行）；`check_links` 三模式 bad_external=0 |
| Canonical 与 robots | 首页/查询页 canonical 不变；`robots.txt` 字节一致且不禁止 `/jobs/remote-rn/` |
| 结构化数据与可见内容一致 | 新页面 BreadcrumbList/CollectionPage 与可见面包屑/H1 一致；首页 FAQ 新增问题在可见与 JSON-LD 同时出现；无 `JobPosting` |
| 未新增可索引招聘 SEO 页面 | 仅 `/jobs/remote-rn/`，`noindex,follow`，不在 sitemap |
| 未修改正式支付 / 未开启 `$19` 提醒 | 支付与商品相关文件未触碰；`data/site.json` 的 `jobs.mode` 仍为 `off` |
| 未弱化既有测试 | 4 套 gates、M1/M1.3、jobs 套件全部通过；`test_m1_homepage` 仅更新 2 处入口路径断言（导航索引 4、页脚链接）以匹配 M2 入口 |

## 7. 结论

M2 对 SEO 的影响范围可控：生产默认 off 构建 375 个既有 HTML 页面逐字节不变、374 个 sitemap URL 与 lastmod 不变、robots/llms/Atom feed 字节不变；sample/live 仅在既有页面导航与页脚各追加 1 个指向唯一新路径 `/jobs/remote-rn/` 的链接，并在首页增加招聘区块与 1 条 FAQ。新页面为自指 canonical、`noindex,follow`、不在 sitemap、无 `JobPosting`、无独立岗位 URL 或空 `/jobs/` 目录页。
