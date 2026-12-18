# M4 隐私、合规与构建产物审计（A17，部分 A18 静态项）

- 生成时间：2026-12-18T15:08:56Z；候选分支 `feature/v2-release-candidate` HEAD `8c596c7899c06b6cb906cd688acaa53ffa860e61`。
- 方式：对 `.tmp/m4-preview/{off,sample,live}` 全部构建文件做正则/结构扫描 + 披露页文本核对；未新增任何数据收集、未发送网络请求（仅本地静态审计与本地 API 读取）。
- 结论：🟢 P0 隐私/合规缺陷 0；以下边界需独立验收人复核法律表述。

## 1. 敏感信息与内部产物扫描

| 模式 | 扫描文件数（累计口径） | API Key/Secret/Token | Provider key | 私钥块 | .env/日志/备份/内部目录 | 内部证据标记 | 禁止残留文件 |
|---|---|---|---|---|---|---|---|
| off | 1187（累计） | 0 | 0 | 0 | 0 + dotenv 0 | 0 | 0 |
| sample | 同上 | 0 | 0 | 0 | 0 + dotenv 0 | 0 | 0 |
| live | 同上 | 0 | 0 | 0 | 0 + dotenv 0 | 0 | 0 |

- 构建产物只包含站点 HTML/静态资源/7 份公开数据导出；不包含 `data/jobs/published/*.json`、`store/jobs.json`、`revocations.json`、审计日志、截图、`.env`、文档或 `.tmp/`。`live` 岗位 JSON 仅在运行时由同源 API 读取；搜索结果中唯一出现在 dist 的 live 岗位 ID 属于 sample 页公开历史样例的 3 条。
- 隐私正则 `evidence_marker` 修正为仅匹配内部标记 `"_evidence"`/`internal_notes`/`audit_ledger`；公开字段 `license_evidence_short`、`residence_evidence` 为 36 项公开字段之一，不构成泄漏。

## 2. 第三方脚本、表单与浏览器存储

| 项目 | 实测 | 结论 |
|---|---|---|
| 外部 `<script src>` | off/sample/live 各 [0, 0, 0]（0 个第三方脚本） | 🟢 页面无外部脚本标签 |
| 内联脚本页 | off 0；sample 3；live 3（仅 JSON-LD + JSON 配置/样例数据脚本，无可执行内联逻辑） | 🟢 |
| 表单 | off 2；sample 3；live 3；全部 `method="get"`（查询器 2 个 + 招聘筛选 1 个，无 POST、无邮箱/电话/简历/执照号输入） | 🟢 |
| 存储 | `checker.js`：0 sessionStorage/localStorage/cookie；`remote-rn.js`：sessionStorage 键仅 `compact-rn-jobs-view`（筛选/排序/展开/滚动，6 小时过期，关闭标签清除）；无 `document.cookie`、无 localStorage | 🟢 |
| 第三方分析 | 页面无外部脚本/像素；Terms/Privacy 保留 Cloudflare Web Analytics 披露（边缘托管分析，M0 已记录） | 🟢 披露一致 |
| 外链属性 | sample 数据外链 0；live 页由 JS 渲染的 `data-external` 链接在浏览器中实测 74 个（38 卡 × 2），全部 `https://` + `target="_blank"` + `rel="noopener noreferrer nofollow"`，不加搜索/筛选查询参数（M3 MODE 校验 + `tools/test_m3.test_10`） | 🟢 |
| 查询词/URL 参数外传 | 查询器 GET 参数仅在本地页面状态；外链由 `canonical_url/apply_url` 原值生成，不拼接 `q/license/sort/residence` | 🟢 |

## 3. 披露页核对（Terms / Privacy / Method / Dataset）

- Terms 页面（内含 Privacy / Terms / Refund 段落）核对项：
| 主题 | 命中 |
|---|---|
| Remote RN job listings | True |
| employer | True |
| not | True |
| offer | True |
| Job listing search and browser storage | True |
| compact-rn-jobs-view | True |
| /api/jobs/remote-rn | True |
| Cloudflare Web Analytics | True |
| Privacy | True |
- Method `#jobs-data`：| 主题 | 命中 |
|---|---|
| jobs-data | True |
| Policy counts | True |
| Employment listings | True |
| separate data type | True |
- Dataset：| 主题 | 命中 |
|---|---|
| verified state board records only | True |
| not included | True |
| Remote RN | True |
- 未出现 `we collect no personal data` 类否认表述；明确说明 URL 参数、sessionStorage、同源 API、雇主链接跳转后适用雇主隐私政策；无新增账户、简历、执照号、Cookie 或第三方追踪。

## 4. 法律/官方表述边界

- 全文扫描 `lawyer/attorney/legal advice/regulator-approved/government-approved/guarantee license/officially approved` 等词：命中均为**免责声明**（如 `It is not legal advice…`、`We do not retain a licensed attorney…`），无“律师审阅”“监管批准”“官方机构”“保证获证/获录”类宣称。
- 政策结论均附官方来源与核验日期；不确定/缺口保留在站长/数据说明清单（`data/data-gaps.json`、Method 页说明），未以推测填充。
- 招聘页 prohibitions：三模式招聘页/查询器文案禁用词（`you qualify / you are eligible / legally authorized / these jobs are available / you can legally work`）命中 0；sample 明示历史研究样例、非实时岗位；live 仅展示经过可信校验且未过期岗位，不承诺录用或资格。
- 结论边界：以上为开发方自测与文本扫描，不替代独立法律/合规复核；独立验收人应复核 Terms/Privacy 披露与实际部署配置一致性（尤其生产 checkout 与 Cloudflare 配置）。

## 5. 构建产物清单（抽样）

- 顶层：375/376 HTML、`assets/`（CSS/JS/数据 JSON）、`_headers`、`robots.txt`、`sitemap.xml`、`llms.txt`、`changes/feed.xml`、`404.html`、公开数据目录。
- `_headers` 无敏感头配置；无 `.env`/私钥/内部报告/审核记录/备份/未发布付费资料；无 `data/jobs/published` 整包静态文件。

## 6. 风险与待独立复核

| 编号 | 级别 | 说明 |
|---|---|---|
| PR-01 | 🟡 P2 | 生产 Cloudflare Web Analytics 与 `_headers` 生效依赖托管配置，本地构建无法实测第三方边缘行为，由独立验收在生产预发布复核。 |
| PR-02 | 🟡 P2 | 法律表述与隐私披露最终合规判断需站长/独立验收人复核；本轮未声称律师或监管批准。 |
