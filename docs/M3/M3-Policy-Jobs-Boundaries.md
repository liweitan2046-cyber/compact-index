# M3 政策数据与招聘数据归属边界

- 目的：确保六协议执照政策数据与远程 RN 招聘研究数据在来源、计数、存储、数据集、Atom、结构化数据、llms.txt 与页面文案上严格分离，互不混算。
- 实测数据快照（2026-12-18T13:07:21Z）：
  - 政策数据：`data/compact-states.json` 306 条州-协议记录 / 51 个州与特区 / 6 个协议（数据日 2026-12-15）
  - 招聘数据：`data/jobs/published/remote-rn.json` 38 条已核实岗位 / 10 家雇主，状态 `ok`，生成 `2026-12-18T12:00:18Z`，有效至 `2026-12-20T04:32:21Z`；`public_fields` 36 项
  - 历史研究样例：`data/jobs/samples.json` 3 条，`sample_date=2026-12-18`，`note="Dated research examples from official employer postings. These roles may have closed."`
  - 生产模式：`data/site.json jobs.mode = off`

## 1. 两类数据边界表

| 维度 | 政策数据（state-compact policy records） | 招聘研究数据（remote RN job listings） |
|---|---|---|
| 来源 | 官方委员会/州委员会公开页面、州法规与官方名单（`data/compact-states.json`、`data/endorsements.json` 等） | 雇主公开职业页面与授权申请系统（`data/jobs/published/remote-rn.json`），人工复核 |
| 覆盖 | 6 个健康职业协议 × 51 州/特区 = 306 条记录 | 仅列出的远程 RN 岗位（sample 3 条历史样例；live 38 条真实岗位/10 雇主）；不是全美远程护理岗位全集 |
| 公开导出 | `assets/data/compacts.json`、`compact-states.jsonl`、`compact-states.csv`、`endorsements.json/.csv`、`datapackage.json`、`checker.json`（字节与基线一致） | 不进入 `assets/data/*` 开放数据集；仅 `/api/jobs/remote-rn`（live 读时校验）与 sample 页面内嵌 |
| Atom / 变更 feed | `changes/feed.xml` 14 条，字节与基线一致 | 不进入 feed、不新增招聘 Atom |
| Sitemap | 374 个 URL，字节与基线一致 | `/jobs/remote-rn/` `noindex,follow`，**不在 sitemap**；无独立职位详情 URL |
| 结构化数据 | Organization / WebSite / WebPage / BreadcrumbList / Dataset / FAQPage 等 | 无 `JobPosting`（全站 0），招聘页仅 WebPage/Breadcrumb/CollectionPage 类，不虚构职位数据 |
| 计数与统计 | 页面计数仅基于政策记录 | 不计入政策计数、不共享 `count`/`Dataset` 字段 |
| 更新与撤下 | 数据日 `data_as_of=2026-12-15`；`content_updates` 与 sitemap lastmod 未批量刷新 | live 每次读取校验 + 前端 5 分钟刷新；48h/截止/关闭自动撤下；过期内容与申请链接不恢复 |
| 存储与隐私 | 静态页面、无额外客户端存储 | URL 查询参数（筛选/搜索/排序）+ sessionStorage `compact-rn-jobs-view`（search/scrollY/at/expanded，6h 内有效，关标签清除）；同源请求 `/api/jobs/remote-rn`；不收集简历/执照号/账户 |

## 2. 页面与机器可读分离证据

| 位置 | 实际文案/行为 | 证据 |
|---|---|---|
| Method `#jobs-data` | `Remote RN job listings are a separate data type`；8 项（Sources / What is included / License wording / Residence limits / Dates / Application links / Unknown or conflicting terms / Limits）；`Policy counts, the changes feed and the open dataset cover state-compact policy records only. Employment listings are not counted as policy records and are not mixed into the dataset or the official excerpts.` | P06、`method.png`、`test_m3.test_11` |
| Dataset 页面 | `The open dataset covers state-compact policy records and verified state board records only. Remote RN job listings on the RN Job Examples page are a separate type of employment research, are not part of these files or counts, and are not included in the CC BY 4.0 state-compact compilation.`；该页 JSON-LD 仅 `Organization / WebSite / WebPage / BreadcrumbList / Dataset` | P07、`test_m3.test_12` |
| Terms | `Remote RN job listings` H3：独立参考、非执照建议、非雇主 offer/决定/背书、申请在雇主网站、48h/截止/关闭移除；sample 追加 `dated historical research examples, not live openings` | P08、`test_m3.test_12` |
| Privacy | `Job listing search and browser storage` H3：URL 筛选/搜索/排序、sessionStorage `compact-rn-jobs-view`（query/scroll/expanded/timestamp，关标签清除）、同源 `/api/jobs/remote-rn`、雇主链接不带搜索/筛选、不要求简历/执照号/账户、Cloudflare Web Analytics 段保留、未声称未收集任何数据 | P08、`test_m3.test_12` |
| llms.txt | off 与基线相同；sample/live 仅在 Compacts 列表后追加 `## Remote RN job listings (separate from policy data)` 4 行，sample 明示 `dated historical research examples…not live openings`，live 说明复核与过期撤下；`Policy counts, the Atom changes feed and the open dataset cover state-compact policy records only.` | `M3-SEO-Diff.md`、`test_m3.test_04` |
| 导出文件 | 7 个 `assets/data/*` 文件三模式与基线逐字节一致（见 `M3-SEO-Diff.md` 表） | `M3-SEO-Diff` |
| 静态资源 | `assets/site.css`、`checker.js`、`remote-rn.js`、`home-jobs.js`、`jobs-validity.js`、`nav.js` 在三模式内哈希一致；无新增静态 JS 文件（`build.py copy_static_assets()` 固定列表） | `test_m3.test_03`、`M3-SEO-Diff` |

## 3. 模式与配置单一来源

- 构建期唯一开关：`site/build.py jobs_mode()` → 环境变量 `COMPACT_JOBS_MODE` 优先于 `data/site.json jobs.mode`；别名 `examples→sample`；非法值回退 `off`。
- 查询器：`checker_jobs_config_script()` 在 off 返回空串；sample/live 输出 `<script type="application/json" data-checker-jobs data-jobs-mode="{mode}">{cfg}</script>`；`checker.js readJobsConfig()` 只从该 JSON 读取 `mode/page/api/timeoutMs/ttlHours/refreshMinutes/sampleDate/sampleDateText`，无硬编码 URL 或模式。
- 招聘页：`data-jobs-browser data-jobs-mode` + `data-jobs-api` + `data-jobs-ttl-hours` + `data-jobs-refresh-minutes` + `data-jobs-timeout-ms`。
- off 验证：查询器无 `[data-checker-jobs]`、无招聘脚本、主内容 0 个 `/jobs/` 链接；compact/state/guide/method 无 `[data-jobs-context]`；全站（含导航/页脚）0 个 `/jobs/` 链接；`/jobs/remote-rn/` 不产出。
