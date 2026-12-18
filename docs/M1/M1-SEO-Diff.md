# M1 SEO 差异说明（改版前 → 改版后）

日期：2026-12-18
对比基线：`.tmp/m1-baseline-dist`（合并提交 `7761065` 的改版前构建）↔ `site/dist`（M1 改动后默认构建，招聘模式 `off`）

## 1. 结论摘要

| 项目 | 改版前 | 改版后 | 结论 |
|---|---|---|---|
| HTML 页面数 | 375 | 375 | 不变（页面集合逐文件一致，无新增/删除） |
| Sitemap URL 数 | 374 | 374 | 不变，顺序逐条一致 |
| Atom Feed 条目 | 14 | 14 | `changes/feed.xml` 逐字节一致 |
| `robots.txt` | — | — | 逐字节一致 |
| `llms.txt` | — | — | 逐字节一致 |
| `_headers` | 440 字节 | 494 字节 | 仅新增 `/assets/nav.js` 的 `Cache-Control: public, max-age=3600` 3 行，其余规则不变 |
| Canonical | 375 页各 1 条 | 375 页各 1 条 | 逐页一致，0 变更 |
| `meta robots` | 仅 `404.html` 为 `noindex,follow` | 仅 `404.html` 为 `noindex,follow` | 0 变更，无新增 noindex |
| Title 变更 | — | 仅 `index.html` | 1 页 |
| Meta Description 变更 | — | 仅 `index.html` | 1 页 |
| H1 变更 | — | 仅 `index.html` | 1 页 |
| Sitemap `lastmod` 变更 | — | 仅 `https://compactindex.com/`：`2026-12-15` → `2026-12-18` | 1 条，其余 373 条不变 |
| 结构化数据 | WebSite、Organization、ContactPoint、WebPage、FAQPage（4 问） | 同类型；FAQPage 5 问（off）/ 6 问（招聘模式开启），与页面可见 FAQ 逐条一致 | 无语义降级，未新增 JobPosting / Review / Rating |
| 首页可见正文词数 | 1,265 | 1,609 | 内容扩充，无删除原有重要信息 |
| 首页内部链接数 | 51 | 117 | 新增职业目录、51 州目录、协议列表与 FAQ/方法入口 |
| 首页外部主机 | compactindex.com、twelve.tools、findly.tools | 同左 | 无新增第三方主机 |
| 首页 HTML 体积 | 30,206 字节 | 39,681 字节 | +9,475 字节（gzip 后远小于此） |
| 首页引用脚本 | checker.js | nav.js（defer）、checker.js | 新增 1 个本地脚本，无第三方脚本 |

## 2. 首页 Title / Meta Description / H1

| 项目 | 改版前 | 改版后 | 理由 |
|---|---|---|---|
| Title | `Compact Index — Verified U.S. Interstate Licensure Compact Status` | `U.S. Licensure Compact Checker — Compare Six Health Profession Compacts \| Compact Index` | 主方案 §04 指定方向：把页面核心任务（Checker）与覆盖范围（六职业协议）写进标题，保留品牌后缀；长度 78 字符，未堆砌关键词 |
| Meta Description | `Check any U.S. state against six health licensure compacts. Official-source status, exact quotes and next steps.` | `Check whether six U.S. health-profession licensure compacts connect your license state and target state. Official-source status, exact quotes and next steps.` | 与 H1/导语一致地描述"执照州 → 目标州"的实际查询动作，保留"official-source / exact quotes / next steps"可信表述 |
| H1 | `Know where your license can actually practice.` | `Check your path to practice in another state.` | 旧 H1 偏断言式口号；新 H1 直接表达查询用途，避免暗示网站判定个人合法执业资格（指令 §H1 要求），全页仍仅 1 个 H1 |

`og:title`、`og:description`、`twitter:title` 随 Title/Description 同步更新，`og:url`、`og:image`、`og:type` 不变。

## 3. 首页结构变化（对 SEO 与内容的影响）

| 区块 | 改版前 | 改版后 |
|---|---|---|
| H2 数量 | 7 | 9（off 模式）：新增 "Explore licensing by profession"、"Start from a state or a compact"；保留 "Check a licensing pathway"、"Licensing changes"、"Applying for a California RN license?"、"How these answers are verified"、"Take your licensing checklist offline."、"Questions before you apply"、"Rules, employer requirements and fees are different things." |
| 职业目录 | 6 张卡片式区块 | 6 行 `dir-list` 目录（协议缩写、全称、官方总数、四段堆叠条 + 计数、详情链接），数据来自 `data/compact-states.json` 实时计算，无硬编码 |
| 州目录 | 首页无完整 51 州列表 | `#explore` 新增 51 个州/DC 链接 + 6 个协议链接，均指向既有页面，无新 URL |
| FAQ | 可见 "Quick answers" 4 问（非折叠） | 5 条可折叠 `<details>`（招聘模式开启时 6 条），问题覆盖协议状态含义、执照州/居住州/执业州差异、是否所有成员州可直接执业、数据更新与官方来源、纠错途径；JSON-LD `FAQPage` 与可见问题逐条一致（`tools/test_m1_homepage.py` 校验） |
| 招聘区块 | 无 | 仅 `jobs_mode() != off` 时输出 `#rn-examples`；默认 off 构建中 `rn-examples`、`data-jobs-mode`、`job-row` 均出现 0 次；不生成 `/jobs/` 目录或任何岗位详情 URL，不输出 JobPosting 结构化数据 |
| 商品入口 | 首页有 $39 区块 | 保留 `#playbook`：$39 一次性、交付说明、`/pricing/` 链接与购买声明；价格与支付入口未改 |
| 官方来源入口 | `/method/`、各协议页 | 保留并在首屏下方、`#explore`、`#guides`、信任区块多处可达；首页本身不新增站外官方主机，官方来源链接仍集中在 374 个既有内容页 |

## 4. 全站页面一致性验证

对 375 个 HTML 逐页剥离公共壳层（skip-link、topline、header、footer、script）后比较正文：

- **373 / 375 页正文逐字节一致**（仅导航与页脚按 M1.1 统一重构）。
- 2 页正文有变化：
  - `index.html`：M1.2 首页重构（见上表）。
  - `tools/checker/index.html`：与首页共用 `checker_form()`，字段标签改为 "Profession & compact / State where you hold a license / Target state"，按钮改为 "Check pathway →"，六个预设改为 2 个直显 + 4 个收进 `<details class="preset-more">`；`data-preset`、`data-checker-*`、`GET` 参数名与判定脚本 `checker.js` 未改。
- Title / Description / Canonical / `meta robots`：除 `index.html` 外 374 页 0 变更。

## 5. Sitemap / Robots / Feed

- `sitemap.xml`：374 条 `<loc>` 与改版前逐条同序；`lastmod` 仅首页由 `2026-12-15` 更新为 `2026-12-18`（`data/site.json` 的 `content_updates["/"]`），其余 373 条保持原日期，无批量刷新。
- `robots.txt`：允许/禁止名单与 `Sitemap:` 行完全一致。
- `changes/feed.xml`：14 条 Atom 条目完全一致，未混入岗位内容。
- 无新增目录页、无 `/jobs/` 路径、无重定向规则变更（`site/dist` 未新增 `_redirects`）。

## 6. 与旧测试的真实冲突及处理

`tools/test_gates.py` 的 `test_29_california_rn_guide_and_sitemap_lastmod` 原先断言 sitemap 中 `lastmod` 推进的条目数 `len(refreshed) == 7`（7 个页面在 2026-12-18 有内容更新）。M1 首页属于实质性重构，`data/site.json` 新增 `content_updates["/"] = "2026-12-18"` 后该集合变为 8 条。

- 处理：仅把该断言改为 `len(refreshed) == 8` 并加注释说明首页在 2026-12-18 被实质性重建，其余 7 页日期不变。
- 未降低任何业务断言：sitemap URL 数、canonical、robots、结构化数据、禁用词、CJK、外部主机白名单、数据矩阵 15,606 组合等断言全部保持原样，`test_gates` 31/31 通过。

## 7. 风险与观察项

1. 首页 Title 变更可能短期影响该页在搜索结果中的展现文案与点击率；Canonical、URL、站点结构与内部链接均未变，无索引风险；上线后应结合 Search Console 观察 2–4 周（M1 不部署生产，未观察）。
2. 首页新增 51 州与 6 协议链接，均指向既有页面，不产生新 URL 与 404（`tools/test_m1_homepage.py` 逐条校验首页与 7 个核心页的内部链接目标存在）。
3. 招聘模式为构建期开关；默认 `off` 时首页不包含任何招聘文案或标记，避免未上线业务被索引。
4. 真实搜索表现（排名、CTR、收录）未实测 —— NOT TESTED，需生产发布后观察。
