# M4 可访问性与设备验收（A18 / A20 可访问性部分）

- 生成时间：2026-12-18T15:11:11Z；分支 `feature/v2-release-candidate` HEAD `2f265d83bc55737ebb83ef21b23faa24823d76d1`。
- 方法：全量 HTML 静态语义盘点 + headless Chrome CDP 真实键盘/焦点/菜单/缩放/溢出实测 + CSS 色彩对比度计算；**未使用真实读屏或真机，单列 NOT TESTED**。
- 结论：🟢 静态与浏览器自测通过；1 项 P2 焦点配色边界待优化；真实读屏/真机未测。

## 1. 静态语义盘点（每模式 375/376 页）

| 模式 | 页数 | 缺 lang | 无 skip link | 无 main | 无 H1 | 多 H1 | 未标注控件 | 缺 ALT 图 | 缺 aria-live 页 | 空按钮 |
|---|---|---|---|---|---|---|---|---|---|---|
| off | 375 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| sample | 376 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| live | 376 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

- 所有页面 `lang="en-US"`、每页一个 `<h1>`、存在 `main` 与 skip link；全部表单控件（3 个 select）有对应 `<label for>`，`aria-describedby` 提示关联；`[data-checker-result]` 使用 `aria-live="polite"`；所有 img 有 alt；无空按钮；无无 rel 的 target=_blank。
- 无 JS 路径（本轮修复）：在查询器表单内新增 `<noscript>` 说明（`checker-noscript`），提示脚本关闭时无法计算交互结果、政策表格与州页仍可读；三模式均渲染该提示。浏览器实测禁用脚本后提示文字可见、表单与标签仍可读、结果区保持隐藏、政策页表格可读。
- 移动导航按钮 `aria-expanded`/`aria-controls` 完整，Escape 关闭并将焦点返回 toggle（浏览器实测）。
- 减少动态效果：`prefers-reduced-motion` 媒体查询存在（1 处）。

## 2. 浏览器交互实测

| 检查 | 说明 | 结果 | 证据 |
|---|---|---|---|
| A18_tab_skip_link | 首个 Tab 聚焦 Skip to content，链接可见 | PASS | {"first": {"tag": "a", "cls": "skip-link", "text": "Skip to content", "href": "#main-content", "outlineStyle": "solid", "outlineWidth": "2px", "outlineColor": " |
| A18_focus_visible | Tab 序列每个可聚焦元素有 2px 实线 outline | PASS | {"sequence": [{"tag": "a", "cls": "brand", "text": "CI CompactIndex", "href": "/", "outlineStyle": "solid", "outlineWidth": "2px", "outlineColor": "rgb(12, 107, |
| A18_mobile_nav_escape | 移动菜单打开 aria-expanded=true，Escape 关闭并焦点返回 toggle | PASS | {"initial": {"hidden": false, "expanded": "false"}, "opened": {"expanded": "true", "navOpen": true, "active": "A:License Checker"}, "after_escape": {"expanded": |
| A18_zoom_200_overflow | 720×450 等效 200% 缩放无横向溢出 | PASS | {"viewports": {"/": {"inner_width": 720, "doc_client_width": 720, "doc_scroll_width": 720, "body_scroll_width": 720, "overflow": false, "offenders": []}, "/tool |
| A20_overflow_matrix | 6 视口 × 12 页 × 3 模式 = 210 组合无横向溢出 | PASS | {"tested": 210, "overflows": []} |
| A02_nojs_fallback | 禁用脚本时 noscript 提示可见、表单/标签仍可读、政策页可读 | PASS | {"checker": {"noscriptText": "JavaScript is off in this browser, so the interactive result cannot be calculated here. The compact status tables and state pages  |

## 3. 文本对比度（WCAG AA 4.5:1）

| 前景/背景 | 对比度 | 结论 |
|---|---|---|
| ink_on_bg | 13.81 | PASS ≥4.5 |
| ink_soft_on_bg | 8.5 | PASS ≥4.5 |
| muted_on_bg | 4.73 | PASS ≥4.5 |
| muted_on_white | 5.29 | PASS ≥4.5 |
| teal_on_bg | 5.69 | PASS ≥4.5 |
| teal_on_white | 6.37 | PASS ≥4.5 |
| teal_dark_on_bg | 8.92 | PASS ≥4.5 |
| white_on_teal | 6.37 | PASS ≥4.5 |
| white_on_ink | 15.45 | PASS ≥4.5 |
| topline_on_teal_deep | 11.7 | PASS ≥4.5 |
| hero_on_teal_deep | 14.3 | PASS ≥4.5 |

- 导航文字、正文、标签、按钮与顶栏/深色区块文本均 ≥4.5:1（最低 `muted_on_bg=4.73`）。
- 焦点指示实际颜色为 `var(--m1-accent) #0c6b63`（后置规则覆盖旧 `#e2a43b`）：白底对比 6.37:1（PASS），深青底 `#0c2527` 对比 2.52:1（<3:1 非文本对比）；页脚已单独使用 `#f2c46d`（深底 9.84:1 PASS）。深色 CTA 带内链接的焦点环属于 P2 视觉优化项（按键仍可见、不影响完成路径），列入 `M4-Open-Issues.md`。
- `.us-map .state:focus { outline: none }` 仅用于地图 SVG 单元，同时以 `.state-shape { filter/stroke-width }` 替代视觉指示（有可见变化，非键盘陷阱），记录为 P2 观察项。

## 4. 缩放与视口

- 200% 缩放等效（720×450 CSS 视口）：`/`、`/tools/checker/`、`/jobs/remote-rn/`、`/pricing/` 全部无横向溢出。
- 溢出矩阵：桌面 1440×900、1280×720，平板 768×1024，手机 390×844、360×800、320×800；三模式 12 页（off 不含招聘页）共 210 组合，0 处横向溢出。
- 真实截图 26 张见 `docs/M4/screenshots/`；`visual-review.html` 汇总。

## 5. 未测项（NOT TESTED，不宣称通过）

| 项目 | 状态 | 说明 |
|---|---|---|
| 真实屏幕阅读器（VoiceOver / NVDA / JAWS）人工走查 | 🔴 NOT TESTED | 当前环境无读屏设备；仅完成语义标记、aria 属性、aria-live 与浏览器键盘实测。需独立验收/站长在真机执行。 |
| iOS Safari / Android Chrome 真机触控、软键盘、读屏 | 🔴 NOT TESTED | 仅 headless Chrome CDP 视口/触摸模拟与溢出实测；真机由独立验收执行。 |
| 真实 INP / 辅助技术可用性评分 | 🔴 NOT TESTED | 无真实用户流量/辅助技术测量。 |
