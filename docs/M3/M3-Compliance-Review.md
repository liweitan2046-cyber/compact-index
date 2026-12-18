# M3 合规与文案边界复核

- 复核对象：M3 新增/修改的所有页面文案、链接、隐私披露、价格与生产配置。
- 结论：🟢 本地实现与自测未发现越界表述；最终合规判断待独立验收。

## 1. 文案边界

| 规则 | 实现/实测 | 证据 |
|---|---|---|
| 不承诺资格、录用、合法工作或岗位可得 | 查询器结果区禁用文案 `You qualify for these jobs` / `You can legally work in this state` / `These jobs are available to you` 命中 0；`remote-rn.js` 去注释小写源码不含 `you qualify` / `you are eligible` / `legally authorized` / `anywhere` / `open now` / `currently hiring` | C01/C08 `bannedInResult=[]`；`test_m3_js` R04；`test_m3.test_05` |
| 区分执照规则与雇主录用决定 | 查询器 note：`A compact pathway is a license rule, not an employer hiring decision. Employers may add their own license, residency and schedule requirements.`；NLC 协议/州详情/州综合/指南均说明雇主可能加条件、Remote≠全美可工作 | C01；P01–P05 |
| sample 明示历史研究样例、非实时岗位、显示核验日期 | 查询器：`Historical research examples from official employer postings, not live openings. These roles may have closed. Examples checked December 18, 2026.`；招聘页卡片 `Research example · checked December 18, 2026`；首页 `Dated research examples from official employer postings. These roles may have closed.` | C01/C01b；J01；MODE |
| live 仅展示可信数据，过期/关闭自动撤下 | 503 → `unavailable` 不展示入口、政策结果保留；10s 超时 → 不展示；TTL 到期 → `No recently verified openings.`；旧详情/申请入口不可恢复 | C09–C11、J04–J06 |
| 州详情文案与状态相容，不推断资格/居住/持照 | 四状态 lead 分别校验；禁止词检查：active 不出现 `not yet issuing`；implementing 不出现 `is an active NLC state`；pending 不出现 `is an active NLC state`/`not yet issuing`；not_member 不出现 active/issuing 表述 | P02a–d、`nlc-state-*.png` |
| 执照措辞与居住限制分开 | 详情 Next steps：`Read Texas licensing rules (license wording)` + `Employer license wording names Texas. That license requirement is separate from any residence restriction: a role can name one state's license while limiting where you live, or the reverse. Confirm both with the employer and the relevant state board.`；同州重复链接去重 | J02、`test_m3_js` R05 |
| 不把招聘写成实时当 sample；不把政策统计与招聘混算 | sample 入口/llms/首页均标历史样例；Method/Dataset/Terms/Privacy 明确分离与不计数 | P06–P08；`test_m3.test_04/11/12/13` |

## 2. 外链与隐私

| 项目 | 实现/实测 | 证据 |
|---|---|---|
| 招聘页外链（live） | 所有 `a[data-external]` 为 `https://`，带 `target="_blank"` 与 `rel="noopener noreferrer nofollow"`；`test_m3.test_10` 校验 sample 无外链；浏览器校验 `MODE_external_links_no_filter_leak`：外链 URL 不含 `q/license/sort/residence` 查询参数 | J02/J04、`MODE_external_links_no_filter_leak`、`test_m3.test_10` |
| 隐私披露 | Privacy 写明 URL 筛选/搜索/排序、sessionStorage `compact-rn-jobs-view`（query/scroll/expanded/timestamp，6 小时有效/关标签清除）、同源 `/api/jobs/remote-rn`、雇主链接不带搜索/筛选、不要求简历/执照号/账户、跳转后适用雇主隐私政策；保留 Cloudflare Web Analytics 段；不声称未收集任何数据 | P08；`test_m3.test_12`；`TERMS_JS.hasNoDataClaim=false` |
| 条款披露 | Terms 写明独立研究、非执照建议、非雇主 offer/决定/背书、申请在雇主网站且适用雇主条款、48h/截止/关闭移除、雇主条件与 compact 规则分开、sample 历史样例句 | P08；`test_m3.test_12` |
| 无新增数据收集 | 未新增表单收集、账户、简历、执照号、第三方追踪脚本；查询器上下文仅读取页面 JSON 配置并发起同源 GET | 代码 diff、`test_m3.test_05`、`test_m3.test_02` |
| 不泄露内部数据 | 公开包仅 `public_fields`（36 项）；内部字段禁止进公开 API/导出；sample 页面为已发布历史样例 | `data/jobs/config.json`、`test_m3.test_03`、J01b |

## 3. 价格与生产保护

| 检查 | 实测 | 证据 |
|---|---|---|
| `$39` Playbook 路径保留 | 加州指南含 `$39` 与 `/pricing/`；`/pricing/` sample 页面 `$39` 在、`$19` 正则不命中；`test_m3.test_13` 通过 | P05、P09、`pricing.png` |
| `$19` 不开放不展示 | 三模式 pricing `main` 内容/可见文本无 `$19`；Tracker/页面无 `$19` 提醒入口 | P09、`test_m3.test_03/13` |
| 不改生产支付/不启用调度 | 未修改支付相关文件；`data/site.json jobs.mode=off`；未改 `data/jobs/store` 调度/生产配置；`build_off` 默认构建 375 HTML/374 sitemap/14 feed | `git status`、`build_off.log` |
| 不推送/不合并/不部署 | 仅在 `feature/v2-policy-jobs-integration` 本地提交；未执行 git push、未合并 main、未部署、未触发生产任务 | 最终回报与 Git 状态 |
| 不新增无关职业招聘 | 仅 `/jobs/remote-rn/`；无 `/jobs/` 空页或重复组合页；无新职业招聘类别 | `build_off.log` 页型清单、`M3-SEO-Diff` |

## 4. 独立验收注意项

- 🟡 合规结论由开发方自测得出，最终宣称合规前需独立验收人复核页面文案与真实渲染（`visual-review.html`）。
- 🟡 未修改 `docs/` 之外既有合同或生产策略；如独立验收要求调整措辞，仅需改 `site/build.py` / `site/static/*.js` 对应字符串并重跑 `test_m3` + 浏览器脚本。
