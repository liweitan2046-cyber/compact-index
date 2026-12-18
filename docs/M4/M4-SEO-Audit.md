# M4 SEO / GEO 全站差异审计（A13–A14）

- 生成时间：2026-12-18T15:08:56Z；候选分支 `feature/v2-release-candidate` HEAD `8c596c7899c06b6cb906cd688acaa53ffa860e61`。
- 基线：M0 归档生产证据（374 URL 响应体、sitemap、robots、feed、llms）与当前正式站只读抓取（2026-12-18；374/374 HTTP 200；sitemap/robots/feed 与 M0 逐字节一致）。
- 候选：`.tmp/m4-preview/{off,sample,live}` 本地 HTTP 实抓（每模式 374 sitemap URL + 额外路径）。
- 结论：🟢 通过（P0=0）；独立验收待复核。

## 1. 三模式规模与完整性

| 模式 | HTML | sitemap URL | 重复 title | 重复 description | H1≠1 | Canonical 非自指 | JobPosting | noindex 页面 | feed 条目 | lastmod 相对 M0 变化 | 缺失内链页 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| off | 375 | 374 | 0 | 0 | 0 | 0 | 0 | 1 | 14 | 1 | 0 |
| sample | 376 | 374 | 0 | 0 | 0 | 0 | 0 | 2 | 14 | 1 | 0 |
| live | 376 | 374 | 0 | 0 | 0 | 0 | 0 | 2 | 14 | 1 | 0 |

- off：375 HTML / 374 sitemap（与主方案 §07 一致）；sample/live：376 HTML / 374 sitemap（仅新增 `/jobs/remote-rn/`，不入 sitemap）。
- 三模式 sitemap URL 集合均与 M0 374 原始地址逐一相等；随机不存在路径 404；`/jobs/` 空目录在 off/sample/live 均 404。
- 三模式 head 字段一致性：title/description/canonical/robots 差异均为 0（`mode_diff={"title": 0, "desc": 0, "canonical": 0, "robots": 0}`）。
- 相对 M0 的 head 差异：仅首页 title/description（M1 首页信息架构改版，已验收）；canonical 374/374 一致、robots 374/374 一致；`robots_diff=0`。
- 相对 M0 链接差异：移除链接 0；新增链接覆盖 374 页且全部落在已批准的 M1–M3 导航/指南/政策/招聘入口模式内，非预期新增 0。
- `lastmod`：仅 `/` 更新为 2026-12-18；无未来日期；未批量刷新 374 页。
- 当前生产站：374/374 200；sitemap/robots/feed 与 M0 字节一致（未变化，未部署）。

## 2. 招聘验收页索引保护（A13 §07）

| 模式 | `/jobs/remote-rn/` HTTP | robots meta | 在 sitemap | 唯一 H1 | 备注 |
|---|---|---|---|---|---|
| off | 404（不产出） | — | 否 | — | 无招聘链接/配置/脚本 |
| sample | 200 | `noindex,follow` | 否 | 1 | 仅历史样例；可爬取但不可索引 |
| live（本地受控） | 200 | `noindex,follow` | 否 | 1 | 不提前开放正式索引 |

- `robots.txt` 未 `Disallow: /jobs`，且保留 `Allow: /`，保证 `noindex` 页可被抓取后看到 noindex 指令；未误拦。
- 全站 `JobPosting` 结构化数据 0 处；未生成独立职位 SEO 页、空页、重复州页或参数页。
- 未来可索引 live 仅作为**独立构建夹具**概念写入验收范围；本轮未修改正式招聘页 `noindex`、未开放 live 索引（`M5.3` 才决策索引）。
- 全站 374 正式 URL 保留，唯一允许新增路径为 `/jobs/remote-rn/`（且 noindex 不入 sitemap）。

## 3. 结构化数据、OG/Twitter、内链、图片与归属

- JSON-LD 解析错误：0；`Dataset` 仅 `/dataset/`（1 页）；`FAQPage` 4 页；`BreadcrumbList` 覆盖全部非 404 页面（373 页）。
- OG/Twitter 缺失 0；图片缺 ALT 0；title/description 缺失 0；H1 唯一且每页 1 个；canonical 全部绝对 `https://compactindex.com/...` 自指。
- 内链：全站 `missing_internal_links={"off": 0, "sample": 0, "live": 0}`；站内链接均指向存在的页面/资源。
- 外链归属：页脚 Twelve Tools / Findly 等原有外链保留（M0 既有，链接门禁 PASS）；未改外链归属；未生成可索引内部审计资料（`docs/M4` 不在构建产物；`/docs/` 不产出）。
- `llms.txt`：off 不出现招聘段（False），sample/live 追加独立招聘说明（True/True），与政策数据分离；未写成实时岗位。
- `changes/feed.xml`：14 条，未混入招聘；与 M3 验收一致。

## 4. 生产只读复核（2026-12-18）

- 生产 sitemap 状态 200、URL 374、与 M0 一致：True；sitemap/robots/feed 字节与 M0 完全相同（True/True/True）。
- 当前正式站仍为旧版（`origin/main 9ba97a3`）；本轮未部署、未修改生产。

## 5. 未做/边界

- 🟡 搜索收录、排名、真实爬虫抓取与 Google Search Console 索引状态未测（需上线后观察；本阶段仅保证技术可抓取性与 noindex 保护）。
- 🟡 未来“可索引 live”仅保留为独立构建夹具要求，不在本轮创建或公开；正式招聘页继续保持 `noindex,follow`。
