# V2-NEXT-STEP-GUIDES-CTA — 2 篇官源“下一步”指南 + checker 无协议结果卡承接（2026-12-25）

基线：`main @ f69e751aef91ce3f18a86d15bc40658b2c663bd8`；开发分支 `feature/v2-next-step-guides-cta`（仅本地 commit）。未 push、未建 PR、未合流 main、未部署、未连 VPS、未写 Cloudflare KV、未触碰 Windows 计划任务 `\CompactIndex\JobsDailySync`（保持 Disabled）。

严守「只加不改」SEO 底线：既有 306 个州协议页、6 个协议主页、51 个州主页、首页、`/pricing/`、`/tools/checker/`、`/guides/california-rn-endorsement/` 的 Title / H1 / Meta Description / JSON-LD 类型零修改；FAQPage 仍仅限 `index` / `method` / `pricing` / `tools/checker` 四页。`site/static/checker.js` 的 `buildResult()` 返回结构与字段零修改，15,606 组合零差异；checker.js 内零硬编码外部 Creem 结账 URL。$39 Playbook 主商品未降级；A21 保持 WAIVED / NOT TESTED。

## 1. 交付内容

| 项目 | 结果 |
|---|---|
| 新增 `/guides/new-york-rn-endorsement/` | 数据 100% 来自 `ENDORSEMENT_BY[("nlc","NY")]` 与 `RECORD_BY[("nlc","NY")]`：明确 New York 非 NLC 成员州（not_member），须向 NYSED Office of the Professions 提交 Form 1；精确费用 $143 Form 1 申请费、可选 Limited Permit $35；列出教育/历史执照核验、Child Abuse Reporting 与 Infection Control 课程要求，并忠实说明官页未列指纹要求；含 Direct answer + 4 指标卡 + 3 条 Common questions（不承诺审批时长）+ 5 步 Executable Action Checklist 表（Task / Owner / Prerequisite / Proof of Completion / Verify Before Paying）+ 官源逐字引文与 `checked_at` + Scope & limits + 条件化 M3 jobs 区块（仅 `jobs_mode() != "off"` 输出，off 模式 0 个 `/jobs/` 链接）+ 底部 $39 Playbook CTA；sitemap `lastmod` = `ENDORSEMENT_BY[("nlc","NY")]["evidence"]["checked_at"]` |
| 新增 `/guides/social-work-compact-2027-timeline/` | 数据 100% 来自 `COMPACT_BY["social-work"]`、`RECORDS_BY_COMPACT["social-work"]`、`CHANGES`（chg-008、chg-009）与 5 条已验证 social-work 换照记录（CA $125 / NY $294 / FL $100 / IL $200 / MA $162）：直击「已立法 ≠ 可领证」（35 州 implementing、0 州发证、4 辖区立法待审 DC/MA/MT/TX、12 州未加入；Inspiring Apps 数据系统预计 Spring 2027）；含 2026 立法里程碑（WI AB 80 / WV SB 703 / AK HB 110）与数据系统进度逐字引文、5 项核心资格要求（无已公布多州收费表）、“What to do before Spring 2027” 5 步核对表、5 州单州/换照路线速查表（官源费用/路线类型/官方链接 + `/tools/checker/?compact=social-work` 入口）+ 官源引文 + Scope & limits + 底部 $39 Playbook CTA；sitemap `lastmod` = `COMPACT_BY["social-work"]["checked_at"]` |
| 共用版式与结构 | 完全沿用 `page_guide_ca_rn()` 温润权威编辑排版、`toc_shell()` 吸顶侧栏（桌面 `.page-toc-rail` sticky + 移动 `<details class="page-toc-mobile">` 默认折叠）、`explore.js` 目录高亮、仅 `WebPage` + `BreadcrumbList` JSON-LD（无 `FAQPage`）、plain-text 页脚纠错提示（`<main>` 内 0 个 `/terms/` 链接）、`cta_link("playbook", ...)` + `purchase_disclaimer_html(dark=True, link_terms=False)` |
| 增量内链（不改存量 Title/H1/Meta/既有链接） | `/compacts/nlc/new-york/` 新增 `id="ny-rn-guide"` 承接卡；`/compacts/social-work/`、`/changes/` 新增 SW 2027 指南链接；`/guides/california-rn-endorsement/` 新增 `id="related-guides"` 可见互链区（不改既有 TOC 锚点清单）；`/pricing/` Free Reference 卡片新增 2 条指南链接；2 篇新指南互链并与 CA 指南构成 Related guides |
| 动态日期修复 | `site/build.py` 中 2026 里程碑月份标签由硬编码改为 `milestone_month_label = f"{MONTH_NAMES_LONG[int(ch008['date'][5:7]) - 1]} {data_year(ch008['date'])}"`，满足 `test_24_fee_labels_pt_fee_breakdown_and_dynamic_dates` 零硬编码年份断言 |
| checker 无协议结果卡 | `site/static/checker.js` 新增纯渲染函数 `nextStepPlaybookHtml(result, compact, home, target)`，追加于 `renderResult()` 的 `nlcNoteHtml` 之后、`attachJobsContext()` 之前；仅 `result.type === "no"` 或 `"not-yet"` 渲染，`"yes"` 与 `"same_state"` 严格返回 `""`；展示 `.result-next-step[data-checker-next-step]`，含克制合规说明（不承诺资格/审批结果、州局费用另计、公开数据永久免费）、主站内链接 `/pricing/`（"Compare the $39 State-to-State Playbook & 25-route tracker →"）、精准免费指南（NLC→CA / NLC→NY / Social Work）；首页 `/` 与 `/tools/checker/` 共用，卡片内 0 个 `/jobs/` 链接、0 个 `creem.io` URL |
| CSS | `site/static/site.css` 紧接 `.result-nlc-license-copy` 新增 `.result-next-step`、`.result-next-step-title`、`.result-next-step-copy`、`.result-next-step-actions`、`.result-next-step-guide` 与 `max-width: 400px` 轻量移动端规则，沿用 `--m1-line` / `--m1-accent` / `--m1-accent-dark` / `--m1-ink-2` 色票 |
| 计数基线（仅 +2） | `tools/production_commerce_gate.py`：`expected_locs = 376 if mode == "off" else 377`；`tools/test_gates.py`：`expected_rels()` 加入 2 篇新指南，精确计数 375 → 377、sitemap 对应基线 +2，唯一 Title / 唯一 Description / Breadcrumbs / plain-text correction hint / FAQPage 仅 4 页等断言全部保留；`tools/checker_regression.js` 在不弱化 `verifyJobsEntry()` 既有断言前提下新增 `expectedNextStepAnchors()` 与 `verifyNextStep()` 正向精确断言 |
| 新增单测与 CI | `tools/test_v2_next_step_guides_cta.py`（6 tests：临时目录重建 off 模式 dist + 指南 HTML/官源费用/州数/引文/toc_shell/JSON-LD/无 FAQPage/off 模式 0 `/jobs/` 链接/sitemap lastmod + Node vm 执行 shipped checker.js 覆盖三模式与 yes/same_state 严格不渲染/无 creem.io + pr-ci.yml 步骤数纯正则与无 PyYAML 兼容）；`.github/workflows/pr-ci.yml` 紧接 `V2-UX-NAV-FILTERS checks` 后追加 `V2-NEXT-STEP-GUIDES-CTA checks`（`permissions: contents: read` 不变）；同步 `tools/test_v2_editorial_polish.py`（21 run / 25 total）与 `tools/test_v2_ux_nav_filters.py`（`test_ci_workflow_step_25`） |
| 既有断言同步 | `tools/test_v2_b01_conversion_ux.py` 对齐基线 `f69e751a` 已生效的 `/jobs/remote-rn/` sample/live 可索引行为：移除 `noindex` 期望，改为断言无 `<meta name="robots"` 且 canonical 自指；其余 B01 断言零弱化 |

## 2. 三模式严格串行门禁与全量回归

环境变量带齐全部公开值（`COMPACT_CHECKOUT_PLAYBOOK_URL`、`COMPACT_DATASET_DOI_URL`、`COMPACT_SAME_AS_URLS`、`COMPACT_RELEASE_BUILD=1`、`COMPACT_PRODUCTION_RELEASE=1`）；严格串行 off → sample → live，每模式依次执行 `site/build.py → tools/production_commerce_gate.py site/dist → tools/test_gates.py → tools/check_links.py`，全部 exit 0：

| 模式 | HTML pages | sitemap `<loc>` | sitemap SHA-256 | commerce gate | test_gates | check_links |
|---|---|---|---|---|---|---|
| off | 378 | 376 | `be63ffe30c1277f6932d4c5a47f237aff891b5f72bf373f010203c1a41a8a7a7` | PASS | 32 tests OK | PASS（0 dead internal / 0 missing assets / 0 invalid anchors / 0 sitemap errors） |
| sample | 379 | 377 | `0406bfde274bed4a7d0a2a8f418ed29bfdac7999969a68376030f6aec7e66a76` | PASS | 32 tests OK | PASS |
| live | 379 | 377 | `0406bfde274bed4a7d0a2a8f418ed29bfdac7999969a68376030f6aec7e66a76` | PASS | 32 tests OK | PASS |

live `site/dist/sitemap.xml`：377 URL、68,346 bytes。相对基线 `f69e751a` 仅新增 2 条永久指南 URL（`lastmod` 分别为官源 `checked_at`）。

全量离线回归（最终 live 构建上全部 exit 0）：

| 命令 | 结果 |
|---|---|
| `python -B -X utf8 tools/test_v2_next_step_guides_cta.py` | 6 tests OK |
| 无 PyYAML 模拟（`sys.modules['yaml'] = None` + unittest loader） | 6 tests OK |
| `python -B -X utf8 tools/test_v2_ux_nav_filters.py` | exit 0 |
| `python -B -X utf8 tools/test_v2_editorial_polish.py` | exit 0 |
| `python -B -X utf8 tools/test_v2_ui_bugfix.py` | exit 0 |
| `python -B -X utf8 tools/test_v2_b01_conversion_ux.py` | exit 0 |
| `python -B -X utf8 tools/test_v2_a02_privacy_funnel.py` | exit 0 |
| `python -B -X utf8 tools/test_v2_a01_thanks_pricing.py` | exit 0 |
| `python -B -X utf8 tools/test_m53_jobs_seo_prep.py` | exit 0 |
| `python -B -X utf8 -m unittest tools.test_policy_freshness` | 11 tests OK |
| `python -B -X utf8 tools/test_data_gates.py --ci` | exit 0 |
| `python -B -X utf8 tools/test_playbook_gates.py` | exit 0 |
| `python -B -X utf8 tools/test_release_gates.py` | exit 0 |
| `python -B -X utf8 -m unittest discover -s tools/jobs/tests -t .` | exit 0 |
| `node tools/jobs/tests/js_harness.js` | exit 0 |
| `node tools/jobs/tests/test_m52_function.js` | exit 0 |
| `node tools/checker_regression.js site/static/checker.js site/dist/assets/data/checker.json ... current` | `pass: true`, `combinations: 15606`, `baseline_policy_conclusion_diffs: 0`, `baseline_original_link_diffs: 0`, `jobs_mismatches: 0`, `failure_counts: {}` |

注：`tools/test_policy_freshness.py` 按文件路径直接执行会因包导入上下文报 `ModuleNotFoundError: No module named 'tools'`；按 `.github/workflows/pr-ci.yml` 同款模块方式 `python -B -X utf8 -m unittest tools.test_policy_freshness` 通过。

## 3. 真 Chrome Headless CDP 实测（live 构建）

本地同源服务器使用仓库自带 `tools/serve_m13.make_handler()`（真实 `/api/jobs/remote-rn` 接口契约，不伪造岗位数据）；`ChromeSession(port=9377)` 真实加载页面、真实鼠标点击、截图。共 **81 / 81 PASS**。

| 范围 | 结果 |
|---|---|
| 2 篇新指南 × 1440x900 / 390x844 / 320x568 | 0 横向溢出、0 console errors、0 runtime exceptions、0 外域请求、0 本地 4xx/5xx；桌面 `.page-toc-rail` `position: sticky; top: 88px`；点击 TOC 锚点后 `.is-active` + `aria-current="location"` 生效，目标顶部约 83.8 / 84.4 px；移动 `<details class="page-toc-mobile">` 默认折叠、点击展开、选锚点自动收起并激活 |
| `/tools/checker/` 与 `/` 真实交互 | TX→CA (NLC) `no` 渲染 `/pricing/` + `/guides/california-rn-endorsement/`；TX→NY (NLC) `no` 渲染 `/pricing/` + `/guides/new-york-rn-endorsement/`；TX→WA (Social Work) `not-yet` 渲染 `/pricing/` + `/guides/social-work-compact-2027-timeline/`；TX→FL (NLC, `yes`) 严格无 `.result-next-step`；首页 `/` 实例同通过；每张卡 0 `/jobs/` 链接、0 `creem.io`；全例 0 errors / 0 external / 0 本地 4xx/5xx / 0 横向溢出 |
| 移动限速 CWV（390x844, 1.6Mbps / 750Kbps / 150ms, 4x CPU） | `/` LCP 316.0 ms、CLS 0；`/pricing/` LCP 268.0 ms、CLS 0（均满足 LCP ≤ 2500 ms、CLS == 0） |

截图（6 张，均保存于 `.tmp/v2-next-step-guides-cta/screenshots/`，不入库，测后清理）：

| 文件 | 字节数 |
|---|---|
| `guide-ny-rn-1440.png` | 222,716 |
| `guide-ny-rn-390.png` | 305,677 |
| `guide-sw-2027-1440.png` | 301,808 |
| `guide-sw-2027-390.png` | 374,314 |
| `checker-next-step-ny-1440.png` | 200,106 |
| `checker-next-step-sw-390.png` | 220,136 |

## 4. 关键资产 LF 归一化 SHA-256

| 文件 | SHA-256（CRLF → LF 后） | 字节数 |
|---|---|---|
| `site/static/checker.js` | `08d687d80019e3d6d712ec94503700b1862475239122aa26b72c8d91fe457888` | 51,137 |
| `site/static/site.css` | `9d6810dea0609204379ab7ae3977dd26513d3e5709aa2f2778b368a4727ff002` | 136,853 |

## 5. 安全边界核对

- 未 push、未建 PR、未合流 main、未部署、未连 VPS、未写 Cloudflare KV。
- `data/*.json`、`functions/*`、`wrangler.toml`、`.github/workflows/deploy.yml`、`tools/jobs/*` 零修改。
- 6 项既有未跟踪保留文件（`docs/CompactIndex-*.md`、`docs/youtube/`、`marketing/youtube-assets/`）原样保留、未添加到提交。
- `data/jobs/locks` = 0；`\CompactIndex\JobsDailySync` = Disabled；headless Chrome 残留 = 0；临时目录 `.tmp/v2-next-step-guides-cta/` 测后清理。

完成后立即停机，等待总指挥独立验收。
