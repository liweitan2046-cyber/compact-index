# M1 首页信息架构与视觉重构 — 设计说明

日期：2026-12-18
分支：`feature/v2-homepage`（基线合并提交 `7761065`）
范围：M1.1 全站导航与页脚、招聘模式开关、M1.2 首页 H1–H7、响应式与交互、可访问性。不含 M2 独立招聘列表页。

## 1. 设计目标

1. 首次访问的英文用户在三秒内理解：这是一个比较六种美国卫生职业跨州执照协议、并指向官方来源的独立查询工具。
2. 首屏直接可完成一次查询（职业协议 → 执照所在州 → 目标州 → 查看结果），无需滚动或弹窗。
3. 视觉保持浅色、克制、编辑式信息层级：白底、细边线、单一强调色、极少阴影、统一圆角；不使用渐变光效、玻璃拟态、装饰插画、假社会证明或任何未经核验的数字。
4. 首页内容全部由 `data/*.json` 与构建期读取的招聘数据生成，没有硬编码岗位或统计数。
5. 不修改任何执照判定规则、商品价格、支付入口与既有 374 个 URL。

## 2. 视觉体系

全部 M1 视觉变量集中声明在 `site/static/site.css` 的 `:root`（`--m1-*`）中，首页规则均带 `.page-home` 作用域，导航与页脚规则全局生效。

| 类别 | 变量 / 值 | 用途 |
|---|---|---|
| 主背景 | `--m1-bg: #ffffff`；`--m1-bg-soft: #f5f7f6` | 页面底色、提示条与目录行悬浮底 |
| 深色面 | `--m1-deep: #0c2527` | 顶部信息条与页脚 |
| 主文字 | `--m1-ink: #101c1b`（17.44:1） | 标题与关键数字 |
| 正文 | `--m1-ink-2: #33413f`（10.67:1） | 段落、导航链接、列表 |
| 次要文字 | `--m1-muted: #5b6966`（5.74:1） | 标签、提示、脚注 |
| 强调色 | `--m1-accent: #0c6b63`（6.37:1）；`--m1-accent-dark: #084b46` | 主按钮、链接、当前导航项、图表 Active 段 |
| 浅强调底 | `--m1-accent-wash: #e7f1ee` | 当前导航项、live 标签 |
| 边线 | `--m1-line: #dfe6e3`；`--m1-line-strong: #c7d2ce` | 分隔、卡片与表单描边 |
| 阴影 | `--m1-shadow: 0 1px 2px rgba(16,28,27,.04), 0 8px 24px rgba(16,28,27,.05)` | 仅查询器卡片与移动端菜单面板 |
| 圆角 | 8 / 10 / 12 / 16 px（按钮、输入、卡片、主卡片） | 统一克制圆角 |
| 容器 | `--wrap: 1200px`；内容宽 `min(1200px, 100% - 48px)` | 桌面主栅格 |
| 状态色 | Active `#0b6f67`、Implementing `#cc8510`、Pending `#4f46e5`、Not a member `#c7ced6`（沿用既有语义色） | 目录条与图例；同时配数字与文字，不只依赖颜色 |

字体：M1 不引入任何 Webfont，使用系统字体栈 `-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif`（`--m1-font`），避免字体下载造成的布局跳动与第三方请求；品牌字标沿用原有衬线字体（`--font-serif`）。

字号层级（首页 `main` 作用域）：

- H1：`clamp(36px, 4.4vw, 54px)`，行高 1.06，字重 720，字距 -0.03em。
- H2：`clamp(24px, 2.6vw, 32px)`，行高 1.15，字重 700。
- H3：18px / 1.3 / 650。
- 导语 `.home-lede`：18px / 1.55；正文与列表 14–15px；标签 11–12.5px 大写字母间距 0.06–0.09em。
- 首屏查询卡片标题 21px；表单标签 11px 大写；下拉框高 46px；主按钮高 46px。

间距体系：区块上下内边距 56–72px（桌面）与 40–48px（≤600px）；卡片内边距 24px（桌面）/18px（手机）；栅格间距 56px（hero 双列）、28px（页脚五列）。

## 3. 信息架构（H1–H7）

页面顺序即优先级：查询 → 职业目录 → 州/协议探索 →（可选）招聘样例 → 政策更新 → 指南与方法 → 付费 Playbook → FAQ → 独立声明。

| 区块 | 锚点 | 目标 | 关键实现 |
|---|---|---|---|
| H1 首屏 + 查询 | `.home-hero` | 说明用途、立即查询、建立可信度 | H1 "Check your path to practice in another state."；导语 "Compare licensing rules across 50 states and DC. See the official sources and what to check next."；独立声明 "Independent reference. Confirm your requirements with the relevant board."；三项事实 `.home-proof`（六协议 / 50 州与 DC / 带日期的官方引文）；右侧 `.checker-card` 内嵌与 `/tools/checker/` 同一表单；桌面 1440×900 首屏完整可见，无需滚动 |
| H2 职业目录 | `#professions` | 用真实数据呈现六种协议 | `ul.dir-list` 六行 `a.dir-row`：缩写徽标、职业名 + 协议全称与官方总数、四段堆叠条 + 计数（Active / Implementing / Pending / Not a member）、`View … →`。数据来自 `counts_for()`；下方图例与 "Counts cover the 50 states and DC" 说明 |
| H3 州与协议探索 | `#explore` | 不知道协议名也能进入 | 左列 51 个州/DC 链接（`.state-directory`），右列六个协议链接（`compact-link-list`，短名与全名相同时不重复显示）与 "Open the full checker →" 按钮、`How official sources are checked` 链接 |
| H4 远程 RN 招聘（模式开关） | `#rn-examples` | 本地验证招聘融合结构，默认 off 完全隐藏 | 仅 `jobs_mode() != off` 时渲染；sample 显示 3 条带日期的研究样例，live 显示构建期读取的已发布岗位（≤3 条、不同雇主、48h 内、未过期），error/empty 显示独立提示条。卡片字段：职位、雇主 + Job ID、执照要求（Compact 四态标签）、决定性条件、居住限制、排班/时区/周末、原文引句；不链接雇主站外页面 |
| H5 政策更新 | `#changes` | 真实变化与生效时间分离 | 最近 3 条已确认变化 + 未来事件分组（`Upcoming · Scheduled` 徽章、`.change-row-upcoming`），每条含日期、协议简称、标题、摘要与 `/changes/#chg-…` 详情入口；数据来自 `data/changes.json` |
| H6 指南、方法与商品 | `#guides`、`#playbook` | 免费查询 / 方法 / 指南 / 付费商品清晰分层 | 两列卡片：加州 RN 指南与 "How these answers are verified"；`#playbook` 保留 $39 一次性购买、"Take your licensing checklist offline."、`Get the Playbook — $39` 与 `/pricing/` 链接及购买声明，未改价格与支付 |
| H7 FAQ 与信任 | `#faq`、`.home-trust-section` | 解释协议含义、居住/执照/执业州差异、数据更新、纠错 | 5 条 `<details class="faq-item">`（招聘模式开启时追加 1 条岗位标签说明，共 6 条），问题与 JSON-LD `FAQPage` 逐条一致；信任区块说明独立信息服务、最终决定权归官方委员会与雇主，并链接 `/method/`、`/terms/#corrections`、`/terms/#privacy-policy` |

## 4. M1.1 导航与页脚

顶部：深色信息条（"Official-source licensure data / Licensure data verified December 15, 2026 / Independent reference · Not affiliated with any commission"）+ sticky 白色主导航（品牌字标 + 六个核心入口）。招聘模式非 off 时在 Updates 之后插入 `RN Job Examples`（sample）或 `Remote RN Jobs`（live），链接指向 `/#rn-examples`（M2 独立页交付前不产生 404）。当前页以 `.is-current` + `aria-current="page"` 双重标注。

移动端（≤900px）：有 JS 时显示 `Menu` 切换按钮（`aria-expanded`、`aria-controls="primary-nav"`、`aria-label` 随状态切换 Open/Close），菜单为绝对定位下拉面板，打开时焦点进入首个链接，`Escape` 关闭并把焦点还给按钮，点击面板外、点击链接、窗口放大到 >900px 均自动关闭；无 JS 时（`html.no-js`）切换按钮隐藏，六个导航链接直接换行平铺可见，`.no-js .main-nav` 规则保证可见性。

页脚：深色五列（品牌与独立声明 + Licensing tools / Reference / About & support / Health-profession compacts），底部保留版权、独立声明、支持邮箱以及 **Twelve Tools** 文本外链与 **Findly** 徽章图（与 origin/main 外链规则一致）。

## 5. 招聘模式开关

统一由 `data/site.json` 的 `jobs` 块与三个环境变量控制，代码中只有 `jobs_mode()` / `jobs_data_dir()` / `jobs_now()` 三个入口，没有散落在模板里的硬编码判断：

| 配置 | 默认 | 说明 |
|---|---|---|
| `jobs.mode` | `off` | 默认构建不输出任何招聘标记 |
| `COMPACT_JOBS_MODE` | — | `off` / `sample` / `live`；别名 `examples` → `sample`；非法值回退 `off` |
| `COMPACT_JOBS_DATA_DIR` | `data/jobs` | 本地验证可指向样例目录 |
| `COMPACT_JOBS_NOW` | 当前时间 | 固定时钟验证 TTL 与截止过滤 |
| `verification_ttl_hours` | 48 | live 只保留 `last_verified_at + 48h > now` 的岗位 |
| `max_homepage_items` | 3 | 最多 3 条、按雇主去重 |

- `off`：不渲染 `#rn-examples`，导航与页脚不出现岗位入口，页面不出现 `data-jobs-mode`、`job-row` 或任何 "remote RN job" 文案。
- `sample`：读取 `data/jobs/samples.json` 的三条带日期研究样例，标签为 "Research example · checked …"，副标题明确 "Dated research examples … These roles may have closed."，卡片不含站外链接。
- `live`：读取 `published/remote-rn.json`，仅 `remote_type=fully_remote`、`valid_until > now`、`last_verified_at + 48h > now` 的岗位，按最近核验时间倒序、不同雇主去重取前 3；标签为 "Verified <date>"。文件缺失或损坏 → error 提示条；无有效岗位 → empty 提示条；两种降级都不影响首屏查询器与页面其余内容。
- 招聘数据在构建期读取并静态渲染，不在首屏发起任何招聘接口请求，因此不会阻塞 LCP。

## 6. 查询器交互决策

- 表单仍是原生 `GET /tools/checker/?compact=&home=&target=`，与 `/tools/checker/` 共用 `checker_form(prefix)` 与 `checker.js`；判定逻辑零改动。
- 字段标签改为任务导向："Profession & compact"、"State where you hold a license"（附 NLC 提示 "For the NLC, this is your primary residence state."，通过 `aria-describedby` 关联）、"Target state"；按钮 "Check pathway →"；空态提示 "Your pathway will appear here"。
- 六个预设保留全部 `data-preset`：前两个（TX→CA Nursing、TX→FL Nursing）直接可见，其余四个收进 `<details class="preset-more"><summary>More examples</summary>`，减少首屏按钮噪音同时保持一键可达。
- 有 JS 时在首页内联渲染结果（URL 不变、结果区 `aria-live`），无 JS 时表单以 GET 提交到 `/tools/checker/?compact=…&home=…&target=…` 深链，由查询页自动计算（深链与 6 个预设均经真实浏览器验证）。

## 7. 响应式断点

| 断点 | 主要变化 |
|---|---|
| ≤1024px | 页脚五列收为三列；hero 栅格间距收紧 |
| ≤900px | 导航切换为菜单按钮 + 下拉面板；页脚两列；hero 单列堆叠 |
| ≤600px | 隐藏信息条圆点/来源/分隔符；按钮与预设最小高度 40px；目录行缩为 92px 缩写列；表单与卡片内边距收紧 |
| ≤390px | H1 固定 30px；预设按钮字号 11px |

五视口实测（1440×900、1280×800、768×1024、390×844、360×800）在 10 个核心页面均无横向溢出，证据见 `M1-Browser-Audit.json` 与 `M1-QA.md`。

## 8. 可访问性决策

- 所有交互元素使用原生 `a` / `button` / `select` / `summary`，无 `div` 伪按钮；`:focus-visible` 统一 2px `#0c6b63` 轮廓（白底对比度 6.37:1），页脚内改用 `#f2c46d`。
- 移动菜单：`aria-expanded`、`aria-controls`、动态 `aria-label`；打开后焦点进入首链接，`Escape` 关闭并返回触发按钮；Tab 顺序为 skip-link → 品牌 → 六个导航项 → 三个下拉 → 提交按钮（浏览器实测记录）。
- 正文对比度：标题 17.44:1、正文 10.67:1、次要文字 5.74:1、强调链接 6.37:1、页脚正文 10.89:1、页脚链接 12.47:1、错误提示 9.4:1、样例标签 7.4:1、live 标签 8.65:1，均 ≥ 4.5:1。
- 状态不只用颜色：目录每行同时给出数字与文字；岗位标签有文字（"Compact license accepted" 等）与 `Research example` / `Verified` 说明。
- `@media (prefers-reduced-motion: reduce)` 关闭全部过渡与动画；无滚动劫持、无自动弹窗、无强制登录、无大面积动画。
- 移动端导航链接与菜单按钮最小高度 44px，表单按钮 46px。

## 9. 已知限制与后续（M2）

- 独立 `/jobs/remote-rn/` 页面、筛选与返回状态恢复属于 M2；本轮导航岗位入口指向首页 `#rn-examples`，不产生 404。
- 首页未使用美国地图 SVG：现有地图资源约 70KB 且依赖状态色，首屏查询清晰度优先；H3 以 51 州文本目录 + 协议列表提供完整可访问路径（地图仍在州/协议详情页保留）。
- 真实用户字段性能（CrUX/RUM）、Safari/Firefox 与真机未测试，已在 `M1-Performance.md` 标注 NOT TESTED。
- 视觉质量是否达到验收标准由站长与独立验收人判断；本文件仅记录设计决策与实现事实。
