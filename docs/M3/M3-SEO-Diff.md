# M3 SEO / 机器可读差异（基线 6fba9da → 当前）

- 对比方式：从 Git 提交 `6fba9da` 归档重建基线三模式站点（`.tmp/m3-baseline-src` → `.tmp/m3-baseline-dist/{off,sample,live}`），与当前工作区三模式构建（`.tmp/m3-preview/{off,sample,live}`）逐页比对。
- 脚本输出：`.tmp/m3-seo-diff.json`（本文件数据来源）。
- 构建引擎：`site/build.py`；招聘开关 `jobs_mode()`（生产 `data/site.json jobs.mode=off`）。

## 1. 三模式 SEO 总览

| 模式 | HTML 页数（基线→当前） | Sitemap URL 数 | Atom feed 条目 | 变更页数 Title / Description / Canonical / Robots / JSON-LD | robots.txt | llms.txt 差异 |
|---|---|---|---|---|---|---|
| off | 375 → 375 | 374（字节一致：是） | 14（字节一致：是） | 0 / 0 / 0 / 0 / 0 | 一致 | 0 增 / 0 删 |
| sample | 376 → 376 | 374（字节一致：是） | 14（字节一致：是） | 0 / 0 / 0 / 0 / 0 | 一致 | 4 增 / 0 删 |
| live | 376 → 376 | 374（字节一致：是） | 14（字节一致：是） | 0 / 0 / 0 / 0 / 0 | 一致 | 4 增 / 0 删 |

- **结论**：三模式 Title / Meta Description / Canonical / Robots meta / JSON-LD 变更页数均为 **0**；`sitemap.xml` 与 `changes/feed.xml` 与基线**逐字节一致**（374 URL / 14 条）；`robots.txt` 一致；无新增索引页面、无 `lastmod` 批量刷新。
- 招聘页 `/jobs/remote-rn/`（sample/live）保持：`robots = noindex,follow`、`canonical = https://compactindex.com/jobs/remote-rn/`（自指）、**不在 sitemap**；off 不产出该页。
- 全站 376 个 HTML（sample/live）中 `JobPosting` 结构化数据出现 **0** 次；`/dataset/` 的 JSON-LD 仅 `Organization / WebSite / WebPage / BreadcrumbList / Dataset`。
- `llms.txt`：off 与基线相同；sample/live 各仅追加 4 行独立招聘段（`## Remote RN job listings (separate from policy data)`），不混入政策计数/数据集：sample 明示 `dated historical research examples…not live openings`，live 说明复核与过期/关闭撤下。

## 2. 政策数据导出（assets/data）字节对比

| 文件 | off | sample | live |
|---|---|---|---|
| `assets/data/checker.json` | 一致 | 一致 | 一致 |
| `assets/data/compacts.json` | 一致 | 一致 | 一致 |
| `assets/data/compact-states.jsonl` | 一致 | 一致 | 一致 |
| `assets/data/compact-states.csv` | 一致 | 一致 | 一致 |
| `assets/data/endorsements.json` | 一致 | 一致 | 一致 |
| `assets/data/endorsements.csv` | 一致 | 一致 | 一致 |
| `assets/data/datapackage.json` | 一致 | 一致 | 一致 |

## 3. 静态资源（三模式内部一致性与基线对比）

| 资源 | 三模式字节一致 | 与基线 off 对比 |
|---|---|---|
| `assets/site.css` | 是 | 已更新（M3） |
| `assets/checker.js` | 是 | 已更新（M3） |
| `assets/remote-rn.js` | 是 | 已更新（M3） |
| `assets/home-jobs.js` | 是 | 已更新（M3） |
| `assets/jobs-validity.js` | 是 | 已更新（M3） |
| `assets/nav.js` | 是 | 已更新（M3） |

## 4. HTML 实质内容差异范围（规范化换行后逐行比较）

| 模式 | 实质内容变化页数 | 仅空白行差异 | 仅 Reset 按钮差异 | 实质变化分组 |
|---|---|---|---|---|
| off | 0 | 365 | 2 | 无（仅首页/查询器多 Reset 按钮；off 不出现任何招聘内容） |
| sample | 111 | 260 | 0 | NLC 协议页 1 + NLC 州详情 51 + 州目录 1 + 州综合 51 + 首页 1 + 查询器 1 + 指南 1 + 方法 1 + 数据集 1 + 条款 1 + 招聘页 1 |
| live | 111 | 260 | 0 | 同 sample（入口文案/模式为 live） |

- 实质变化仅限 M3 要求的 111 个页面；其余 265 页仅模板空行差异，SEO 标签与可见政策内容不变。
- 招聘页新增反向链接与返回恢复逻辑不改变其 `noindex,follow`、canonical、无 JobPosting、不入 sitemap 的设定。

## 5. 浏览器内验证（与 SEO/机器可读相关）

- P06：`/method/#jobs-data` 8 项边界；P07：`/dataset/` 招聘分离说明且无 JobPosting；P08：Terms/Privacy 披露完整；P09：`/pricing/` `$39` 在、`$19` 无。
- `test_m3.test_03`：off/sample/live 的 sitemap 数量、feed、数据导出哈希与静态资产哈希断言通过；`/pricing/`、`/brandpack/` 主内容三模式一致但页眉/页脚模式相关导航不同。
- `test_m3.test_04`：llms.txt 分离断言；`test_m3.test_14`：启用模式全部内链（含新上下文链接）解析通过；`tools/check_links.py` 对最终 off 构建 PASS（dead internal 0 / missing assets 0 / invalid anchors 0 / disallowed external 0 / sitemap errors 0）。
- 未做：搜索引擎真实收录监测、第三方 SEO 工具评分——留待发布后或 M4.2。
