# M2 设计说明：`/jobs/remote-rn/`

- 分支：`feature/v2-remote-rn-jobs`（基线 `e8dfaf2`）
- 范围：唯一新增页面 `/jobs/remote-rn/`（Remote RN Job Requirements）的信息架构、视觉体系、组件、响应式、无障碍与状态设计
- 相关文件：`site/build.py`（`page_remote_rn`、`_rn_sample_card`、导航/页脚/首页入口）、`site/static/jobs/remote-rn.js`、`site/static/jobs/jobs-validity.js`、`site/static/site.css`（M2 样式块）、`site/static/home-jobs.js`

## 1. 设计目标与约束

1. **先比较，再申请**：页面是远程 RN 岗位的「要求对照表」，不是招聘门户；不代投、不收简历或执照号、不要求注册、无 AI 生成。
2. **事实可核对**：每个字段来自雇主官方招聘页并注明最近核验日期；未公开写 `Not stated` / `Not publicly stated by the employer.`，不推断个人资格、不把地点标签当居住要求、不把 Remote 写成 Anywhere。
3. **沿用 M1.3 视觉体系**：藏青/墨绿强调色、白与浅灰底、克制边线、统一栅格、非巨大卡片、无装饰图标/渐变/大面积彩色标签/机械堆叠/重复说明/巨大 Hero。
4. **唯一新路径**：仅 `/jobs/remote-rn/`，无 `/jobs/` 空目录页、无独立岗位详情 URL、无批量州筛选 SEO 页；`off` 模式完全不产出该页。
5. **渐进增强**：live 静态 HTML 不承诺实时岗位；sample 静态 HTML 在无 JS 时可读；脚本失败一律 fail-safe（0 岗位，不显示未确认内容）。

## 2. 信息架构

```
Topline（全站）
Header / 主导航（非 off 模式在索引 4 插入 Remote RN Jobs → /jobs/remote-rn/）
Breadcrumbs：Home → Remote RN Job Requirements
Header.jobs-intro
  eyebrow：Remote RN roles
  H1：Remote RN Job Requirements
  lede：Compare license requirements, residency restrictions and schedules before you apply.
  summary（role=status, aria-live=polite）：有效岗位数、有效雇主数、最近复核日期 / 加载提示 / sample 历史样本说明
  coverage：覆盖范围与「不是全美所有远程护理岗位」声明
  links：How we verify listings（/method/）· NLC rules（/compacts/nlc/）· Open the license checker（/tools/checker/?compact=nlc）
Section.jobs-browser（aria-label="Remote RN job listings"）
  noscript（live：无 JS 说明 + NLC/查询器链接；sample：静态示例仍可读说明）
  Toolbar
    [移动] Filters 按钮（aria-expanded / aria-controls=jobs-filters / 已选数量徽标）
    Search（label 可见：Search；placeholder：Job title or employer）
    Count（Showing X of Y verified openings）
    Sort（Recently verified / Newest posted）
  Filter form#jobs-filters（桌面内联；≤900px 折叠面板）
    第一行：License requirements | Work timezone | Weekend schedule
    更多条件（details/summary 折叠）：Role category | Experience | Residence requirements | Specialty | Employer
    Actions：Clear all | Show results（移动面板内）
  Active filter chips（已选条件，单项 × 删除 + Clear all）
  State box（loading / no-results / empty / unavailable / timeout）
  Job list（article.rn-job 卡片，折叠态 + 列表内展开详情）
Section.jobs-method（How these listings are checked，四段：来源与纳入条件、复核与撤下、措辞边界与免责声明、不代投与联系邮箱）
Footer（全站；非 off 模式含 Remote RN Jobs 链接）
```

### 2.1 入口与双向连接

- **首页**：非 off 模式首屏 `home-rn-link`、`#rn-examples` 区块「Compare all remote RN roles →」均指向 `/jobs/remote-rn/`；live 首页区块读取同一 `/api/jobs/remote-rn`，取 3 条不同雇主有效岗位。
- **主导航/页脚**：非 off 模式插入 `Remote RN Jobs`（sample 构建标签为 `RN Job Examples`）；off 模式不插入、页脚无链接。
- **查询器/政策页**：页内 intro 链接与 noscript 链接可进入 `/compacts/nlc/`、`/tools/checker/?compact=nlc`；详情「Check NLC rules」指向 `/compacts/nlc/`。与查询器为普通链接连接，不预填任何未确认的居住/持照州，不输出 `You qualify/eligible/legally work`。

## 3. 视觉体系（沿用 M1.3）

| 令牌 | 值 | 用途 |
|---|---|---|
| `--m1-bg` / 卡片底 | `#ffffff` / `#fff` | 页面与卡片 |
| `--m1-bg-soft` / 面板底 | `#f5f7f6` / `#fbfcfc` / `#f8faf9` | 筛选面板、详情块、状态框 |
| `--m1-ink` / `--m1-ink-2` | `#101c1b` / `#33413f` | 标题 / 正文 |
| `--m1-muted` | `#52615e` | 标签、辅助说明、计数 |
| `--m1-line` / `--m1-line-strong` | `#dfe6e3` / `#c7d2ce` | 边线与控件边框 |
| `--m1-accent` / `--m1-accent-dark` / `--m1-accent-wash` | `#0c6b63` / `#084b46` / `#e7f1ee` | 链接、选中态、chips、焦点环 |
| 冲突提示 | 边框 `#e2bfa8`；错误态底 `#fdf6f2`、边 `#e6c3b4`、标题 `#7a3a22` | 执照措辞冲突与接口不可用 |
| 字体 | `--m1-font` 系统无衬线；等宽用于 Job ID | 与 M1.3 一致 |
| 栅格 | `.page-jobs .wrap { width: min(1200px, calc(100% - 48px)) }`；≤600px 32px 边距；≤390px 24px | 统一 1200 栅格 |

- H1 桌面 `clamp(30px, 3.2vw, 40px)`（`M2-Layout-Metrics.json` 实测 h1 盒高：1440 宽 43.19px；390/360/320 宽两行合计 62.63px），≤600px 29px；非巨大 Hero，intro 底部 18px 分隔线。
- 卡片：`article.rn-job` 白底、1px `--m1-line`、圆角 12px、内边距 14px 16px；桌面宽 1200px、高约 196px；平板 720×264；移动 366×426。
- 无装饰图标、无渐变、无大面积彩色标签；标签沿用 `.job-tag`（sample 标签 `is-sample`）与 `.job-flag`（`Compact preferred`）。
- 按钮：`.btn` 主按钮 teal；`.page-jobs .btn-outline` 白底细边（Clear all、Filters、次要操作）；`.btn-teal`（Show results）。

## 4. 组件结构

### 4.1 折叠态卡片（`article.rn-job`）

```
.rn-job[data-job-id][data-compact-rule]
  .rn-job-head
    .rn-job-heading
      h3.rn-job-title            职位名
      p.rn-job-employer          雇主 + Job ID
    p.rn-job-tags                最近核验标签（live: Verified <日期>；sample: Research example · checked <日期>）+ Compact preferred 旗标
  dl.rn-job-key（4 列 → 平板 2 列 → 移动 1 列）
    License   最重要执照要求（互斥桶标签 + specified_licenses 副行）
    Residency 决定性居住/州限制（Must live in / Restricted to / Near posted locations / Not stated）
    Schedule  时区 · 周末（Weekends required / No weekends / Weekends not stated）
    Experience 经验档（1 year or less / 2–4 years / 5 or more years / Not stated）
  .rn-job-foot
    .rn-job-posted                原始发布日期（存在时；不把核验时间当发布日期）
    button.rn-job-toggle[aria-expanded][aria-controls]  View requirements / Hide requirements
```

关键限制（执照、居住、时区/周末、经验）全部在折叠态可见，不藏在展开中；薪资仅在存在时于展开态展示，不估算。

### 4.2 展开详情（列表内，无独立 URL）

7 个区块（`rn-detail-block`，桌面 2 列、移动 1 列）：

1. **License requirements**：Compact 规则标签、Compact preferred（Yes — preferred, not required / No）、Conflicting wording（Yes — verify with the employer before applying / No）、Specified licenses、执照短引（Employer license wording (short quote)）、RN 资格短引（RN qualification wording (short quote)）、未明确时的确认提示。
2. **Location and residency**：原始地点标签（location_label）、居住规则与允许州、说明「The posting location label is not a residency requirement, and remote does not mean the employer accepts applicants from every state.」、患者所在州（patient_states，未公开显示 Not stated）、时区。
3. **Schedule**：班次文本（shift_text）、周末规则、是否提及夜班（Mentioned in the shift details / Not stated）、差旅。
4. **Experience**：Required experience、Preferred experience、最低年限（as stated in the posting）。
5. **Compensation**：仅当 `salary_text` 存在时展示雇主原文；未公开时「Not publicly stated by the employer.」+「Only amounts the employer states are shown. Compact Index does not estimate pay.」
6. **Source and verification**：最近核验日期、撤下规则（48 小时/雇主截止/关闭）、远程依据短引、来源说明；sample 模式说明为研究示例、不提供外链。
7. **Next steps**：`View employer posting` / `Open employer application page`（live，官方链接，`rel="noopener noreferrer nofollow"`，新窗口）；`Check NLC rules`（/compacts/nlc/）；`Copy question for employer`；不代投声明；sample 模式显示「Research example — these roles may have closed. Re-check the employer's current posting before applying.」

「Questions to ask the employer」按实际缺口生成（`questionsFor`）：执照 unclear/preferred/conflict、居住未公开、周末未公开、时区、班次、经验、差旅、患者州、薪资；完整岗位显示「The posting states these requirements clearly. Confirm the details with the employer before applying.」。每条问题提供 `Copy` 按钮：优先 `navigator.clipboard.writeText`（单击复制、状态「Copied question to clipboard.」、按钮短暂变 `Copied`）；不可用时回退到只读 `textarea` 自动聚焦并全选 + 提示「Clipboard access is unavailable. The question is selected below — press Ctrl+C or Command+C to copy.」。问题为本地模板，不调用任何 AI API、不自动发送。

### 4.3 筛选面板

- 第一行三组：License requirements（Compact required / Compact accepted / Compact preferred / Compact not accepted / Compact wording unclear / Verify with employer (conflicting wording)，只展示有数据项）、Work timezone（Eastern/Central/Pacific/Multiple/Other/Not stated，mountain 为 0 不展示）、Weekend schedule（Weekend availability required / No weekends required (stated in the posting) / Not stated）。
- 「More filters」折叠：Role category（Case management / Utilization review / Telephone triage）、Experience、Residence requirements、Specialty（真实值列表，可滚动）、Employer（10 家）。
- 每个选项带真实计数（`.rn-check-count`），`:has(input:checked)` 高亮；`<details>` 保持用户展开状态；数据变化时才重建控件（`controlsSig`）。
- 桌面内联展示；≤900px 默认隐藏，点击 `Filters` 打开（`.jobs-filters.is-open`，`max-height: 82vh; overflow-y: auto`，底部 actions sticky），`Show results` 或 `Escape` 关闭；打开时面板顶部滚动到 sticky header 下方；关闭后焦点回到 `Filters` 按钮。
- 已选条件 chips：显示当前筛选，单项 × 删除、`Clear all` 一键清空、搜索也作为 chip 显示。

## 5. 交互与状态

| 交互 | 行为 |
|---|---|
| 筛选/搜索/排序 | 同字段 OR、跨字段 AND；即时更新计数、卡片、chips、徽标；URL 通过 `history.replaceState/pushState` 同步（`?license=&tz=&weekend=&role=&exp=&residence=&state=&specialty=&employer=&q=&sort=`），不刷新页面 |
| 无效 URL 参数 | `parseQuery` 忽略非法值、`q` 截断 80 字符、`sort` 非 `posted` 回退 `verified`；不抛异常 |
| 返回/前进 | `popstate` 恢复筛选与滚动位置（`compact-rn-jobs-view` 会话存储，不用 localStorage 存岗位数据） |
| 返回页面 | `pagehide` 保存视图；回访恢复筛选与滚动；`visibilitychange(visible)`、`focus`、`online`、`pageshow(persisted)` 重新拉取并按浏览器时钟复核 |
| 排序 | 默认 Recently verified（核验时间倒序，同时间按原始发布日期，未知日期排后，最后按雇主/岗位 ID 稳定排序）；可选 Newest posted（原始发布日期倒序，不把核验时间当发布日期） |
| 刷新 | `setInterval` 每 `data-jobs-refresh-minutes`（生产 5 分钟）；`AbortController` 超时默认 10s（`data-jobs-timeout-ms` / `data-jobs-config.timeoutMs`），正文解析同受保护；请求序号防迟到覆盖；成功/失败/超时均释放 inflight；失败不自动无限重试，提供 Retry 按钮与 `online` 恢复 |
| 到期/关闭 | 按最近 `valid_until` 设定时器，到期本地核验撤下；下次刷新/online/visible 读时核验撤下已关闭岗位；不用旧岗位填补空态 |
| 无 JS（live） | 静态只显示 noscript 说明与 0 卡，无实时承诺；工具栏/搜索/筛选/状态隐藏 |
| 无 JS（sample） | 3 条静态卡片可读（含核验日期与示例标签），noscript 说明筛选需 JS |

状态框 `div.jobs-state`：`role="status" aria-live="polite"`，`data-state` 取值 `loading | ok | no-results | empty | unavailable | timeout`；标题 `.jobs-state-title` + 正文 `.jobs-state-body` + 操作按钮（Clear filters / Retry / NLC rules / License checker）。空供给时 `jobs-browser.is-empty-supply` 隐藏工具栏、筛选与 chips。

## 6. 响应式断点

| 断点 | 变化 |
|---|---|
| 默认（≥1025px） | wrap 1200；toolbar 三列（搜索 / 计数 / 排序）；筛选内联 3 列 + more 3 列；卡片 key 4 列；详情 2 列；`Filters` 按钮隐藏 |
| ≤1024px | more 2 列；详情 dl 124px；卡片 key 4 列 |
| ≤900px | toolbar 区域布局（search 跨行、toggle+sort、count）；筛选默认隐藏、`Filters` 按钮显示；筛选 1 列、more 1 列；`Show results` 显示；选项/摘要/复制/切换按钮 min-height 44px；chip × 44px；卡片 key 2 列；详情 1 列；dl 132px |
| ≤600px | wrap 边距 32px；H1 29px；搜索 label 隐藏；卡片 head 纵排、标签左对齐可换行；卡片 key 1 列；dl 单列；toggle/copy 100%；状态框内边距收紧 |
| ≤390px | wrap 边距 24px；标题 16px；卡片内边距 12px |

实测（`M2-Layout-Metrics.json`）：1440/1280/768/390/360/320 全部 `overflow=false`；筛选面板打开、卡片展开、sample 各视口、首页 live 移动端/320 均无横向溢出。

## 7. 无障碍

- 语义：`header` / `section` / `article` / `form` / `dl` / `h1`–`h5` 层级；唯一 H1；面包屑 `nav aria-label="Breadcrumb"` + JSON-LD BreadcrumbList。
- 状态播报：摘要 `role="status" aria-live="polite"`、计数 `role="status" aria-live="polite"`、状态框 `role="status" aria-live="polite"`、复制状态 `aria-live="polite"`；列表 `aria-live="polite"`。
- 控件：`Filters` 按钮 `aria-expanded` / `aria-controls="jobs-filters"`；展开按钮 `aria-expanded` / `aria-controls` 指向详情 `id`；筛选组 `<fieldset><legend>`；输入/下拉均有 `<label for>`。
- 键盘：所有交互控件可 Tab 到达；焦点环 `outline: 2px solid var(--m1-accent)`（实测 `keyboard_focus: solid 2px`）；`Escape` 关闭移动筛选面板并归还焦点；`details/summary` 原生键盘支持。
- 触摸：移动端选项、摘要、chips 删除、展开/复制/下一步按钮 min-height ≥44px；实测 98 个可交互目标全部 ≥44px（`below44=[]`）。
- 文本：所有动态内容以 `createElement`/`textContent` 渲染，无 `innerHTML`；长标题/雇主/URL `overflow-wrap: anywhere`。

## 8. 文案边界

- 禁止：`You qualify` / `eligible` / `legally authorized` / `Anywhere` / `Open now` / `Currently hiring`；`does not confirm you qualify` 作为明确免责声明保留（测试先剔除该否定短语再检查）。
- 未公开统一写 `Not stated`（或详情中的 `Not publicly stated by the employer.`）；不估算薪资、不推断资格、不把地点标签当居住要求、不把 Compact accepted 写成满足雇主全部要求。
- 不收集：无 email/password/file/tel 输入、无 `action=` 表单、无简历/执照号字段、无账号注册；联系邮箱为 `support@compactindex.com`。
- 公开页面与数据不含内部审核字段、证据路径、HTTP 日志、系统盘符路径、个人敏感数据或凭据。
