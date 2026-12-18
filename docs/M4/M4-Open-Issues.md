# M4 未关闭问题与风险清单

- 生成时间：2026-12-18T15:11:11Z；分支 `feature/v2-release-candidate` HEAD `2f265d83bc55737ebb83ef21b23faa24823d76d1`。
- 统计：**P0 = 0（已关闭/无未决）；P1 = 1（A21 待站长执行，不阻塞独立验收但上线前需完成或豁免）；P2 = 7（NOT TESTED / 说明 / 视觉优化）**。
- 本轮实际缺陷修复：① 查询器无 JS 说明缺失（已在 `site/build.py` 增加 `<noscript>` 提示并重建三模式 + 复测 `A02_nojs_fallback` PASS）；② 首轮 A19 测得桌面 live 招聘页 CLS 0.364（>0.1，加载完成插入岗位卡片把下方区块推入视口），已在 `site/static/site.css` 与 `site/static/jobs/remote-rn.js` 为加载中的列表预留首屏高度，重建三模式后复测 27/27 浏览器检查、全站审计、M2 JS 单测与性能（修复后数值见 `M4-Performance.md` 第 6 节），A19 通过；③ 审计脚本自身缺陷（提交解析、正则转义、基线键名）已在交付前修复并重跑。M3 遗留三项整改已在 `fix(m3)` 提交（a762a17）完成并推送。

| 编号 | 关联项 | 级别 | 状态 | 问题/风险 | 处置建议/负责人 |
|---|---|---|---|---|---|
| OI-01 | A21 | P1 | OPEN（BLOCKED 待站长） | 5 人真实用户理解测试未执行 | 按 `M4-User-Test.md` 5 人任务表执行并回填；上线前完成或站长书面豁免。 |
| OI-02 | A20/A18 | P2 | OPEN（NOT TESTED） | 真实 iOS Safari / Android Chrome 真机与真实读屏（VoiceOver/NVDA/JAWS）未实测 | 独立验收/站长在真机执行；当前仅有 headless Chrome CDP 视口仿真、210 组溢出矩阵、200% 缩放与静态语义/键盘实测。 |
| OI-03 | A19 | P2 | OPEN（NOT TESTED） | 真实用户 INP 与生产 CDN 性能未测 | 上线后以生产 RUM/Lighthouse 补测 p75 INP ≤200ms、移动 LCP ≤2.5s；当前仅有本地实验室冷缓存中位数。 |
| OI-04 | A18 | P2 | OPEN（已知视觉细节） | 深色 CTA 带内焦点环对比度 2.52:1（白底 6.37:1 通过，页脚已用 #f2c46d） | 后续在深色区块覆盖 `outline-color` 为浅色（如 #f2c46d）以提升非文本对比；不影响键盘可见与路径完成。 |
| OI-05 | A18 | P2 | 观察项 | 地图 SVG 单元 `.state:focus { outline:none }` | 已有 `.state-shape` filter/stroke 替代视觉指示，非键盘陷阱；后续可补充高对比描边。 |
| OI-06 | A08 | P2 | 说明（非缺陷） | sample 历史样例与 live 当前公开岗位有 3 个相同 source_job_id | 样例为 2026-12-18 公开岗位历史快照，仅含公开字段、无申请链接/API；页面明确标注 Historical research examples。独立验收知悉即可。 |
| OI-07 | A15 | P2 | 说明（平台差异） | Windows 本地构建 JSON 为 CRLF，`datapackage.json` bytes 字段与生产 LF 构建差 3 个数 | LF 归一化后 7/7 导出语义一致；生产 CI（Linux）输出与 M0 一致。无需改数据。 |
| OI-08 | A17 | P2 | 待独立复核 | Cloudflare Web Analytics / `_headers` 边缘生效与法律披露最终合规判断 | 需独立验收人在预发布/生产配置下复核；本轮不声称律师或监管批准。 |

## 状态口径

- **P0 未决 = 0**：A01–A20 自测与自动化门禁全部通过（见 `M4-Test-Results.json` 的 gate 行）。
- P1 仅 A21（真实用户测试待站长执行）；不伪造结果，不宣称 A21 通过。
- 所有 P2 均为未测/说明/视觉优化项，不影响本轮“待独立验收”结论；真机与读屏、真实 INP 在独立验收阶段补测并留档。
