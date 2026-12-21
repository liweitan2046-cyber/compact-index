# V2-A01：年限筛选修复（P1-01）+ 时区/居住拆解（P1-02）+ 付款反馈去断言（P1-03）+ 只读 PR CI（P1-06）

- 日期：2026-12-21
- 分支：`feature/v2-a01-filters-thanks-ci`（基线 `main == origin/main == f38e389fa0fc3e2f96bc9ba9adfaeab16f325d24`；仅本地提交，未 push、未合并 main）
- 状态：待总指挥独立工程验收
- A21：**WAIVED / NOT TESTED (owner decision 2026-12-19)**（未改写为 PASS）

## 1. 范围与边界

允许修改的文件（全部落在本地提交）：

| 文件 | 变更 |
| --- | --- |
| `site/static/jobs/remote-rn.js` | P1-01 年限解析、P1-02 时区/居住/班次拆解 |
| `site/build.py` | P1-03 `/thanks/` 与 `/pricing/` `#checkout-thanks` 中性交付文案 + 去除重复退款提示 |
| `tools/jobs/tests/js_harness.js` | 保留 J01–J22，追加 J23–J30（30 cases） |
| `tools/test_v2_a01_thanks_pricing.py` | 新增，4 tests |
| `.github/workflows/pr-ci.yml` | 新增，只读 PR CI |
| `docs/M5.3/V2-A01-Filters-Thanks-CI-2026-12-21.md` | 本报告 |
| `docs/CompactIndex-V2-Tracker.md` | 追加 V2-A01 章节 |

未触碰：`deploy.yml`、`functions/*`、`wrangler.toml`、`data/*.json`、`data/jobs/sources.json`、`data/jobs/store/*`、`docs/M4.1/release-candidate/*`、`tools/test_m411.py`、`site/static/funnel.js`；两个未跟踪文档 `docs/CompactIndex-Gemini-Handoff-2026-12-19.md` 与 `docs/CompactIndex-V2-Audit-2026-12-20.md` 保持未跟踪未改；未运行 `daily_sync_job`、未写 KV、未 SSH VPS、未改 `\CompactIndex\JobsDailySync`（仍 Disabled）；未 push/merge/部署/真实付款。临时产物全部在 `.tmp/v2-a01-verify/`（gitignored，未入库）。

## 2. 实施要点

### P1-01 年限筛选（`remote-rn.js`）
- 归一化破折号统一为 `-`；支持英文数词与括号数字：`one (1)`、`two (2)`、`three (3)`、`five (5)`、`two` 等。
- 月数折算：`18 months` → 1.5、`6 months` → 0.5、`24 months` → 2、`60 months` → 5。
- 范围/下界：`3-4 years`/`3 to 4 years` 取下界 3 → `y2_4`；`4+ years` → 4 → `y2_4`；`5+ years` → 5 → `y5plus`；`minimum 2 years` → 2。
- 区分 required / preferred：`1 year required + 3 years preferred` → `le1`；纯 preferred 文本不产生年限 → `not_stated`。
- 复杂路径归 `see_requirements`（展示 `See employer requirements`）：`X or Y years` 双路径、`, or ... experience` 非学历等价分支、`including/of which/within which` 专科嵌套年限；例外保留：`Graduate of ... or Bachelor's degree and 2–4 years` → `y2_4`、`..., or equivalent combination of education and experience` 不判复杂。
- 优先兼容可选结构化字段：`experience_parse_status`、`experience_min_years`（`see_requirements|complex|ambiguous|conflict|needs_review|unclear` → `see_requirements`；`not_stated|none` → `not_stated`；有 `experience_min_years` 则按年数分桶）。
- 新增 `EXPERIENCE_LABELS.see_requirements = "See employer requirements"`，`EXPERIENCE_ORDER = ["le1","y2_4","y5plus","see_requirements","not_stated"]`。
- 无任何职位 ID 硬编码。

### P1-02 时区 / 居住 / 班次拆解（`remote-rn.js`）
- 新增上下文敏感 token 识别（`ZONE_LOOKUP`、`timezoneTokens`）：识别全称与 `ET/EST/EDT/CT/CST/CDT/MT/MST/MDT/PT/PST/PDT`，仅在明确时区上下文（`time zone(s)` 列表、时间后代码、`8:30-5:00` 范围后代码、`ET/CT`、`MST and PST`、结构化字段、整行仅为代码）下生效。
- `Connecticut (CT)`、`CT residents only; Monday-Friday 9-5 ET`、`Remote in Connecticut (CT); Monday-Friday 9am-5pm ET` 不误判为 Central。
- `timezoneInfo(input)` 把 `work_timezone` 按 `;`/换行分段：含居住关键词（`located in/reside/live in/residency/must be based/...`）的段归 `residenceZones`；含时区 token 的班次段归 `shiftZones` 并保留 `shiftWindow` 原文；结构化字段 `residence_zones`/`shift_timezone`/`shift_window` 优先。
- `buckets` 与 `bucket`：单键取该键；多键取 `multiple`；居住时区段但无班次时区时 `bucket=not_stated` 且保留 `residenceText`（不把居住限制误算成 4 个工作时段）。
- `timezoneMatches(job, selected)` 以 `buckets` 命中（选中任一即可），因此 R3831 选 `mountain`/`pacific`/`multiple` 均命中；`timezoneOptions(jobs)` 对 `[bucket].concat(buckets)` 去重计数。
- 卡片与详情同时展示居住限制与班次并保留原文：卡片 Residency 子行 `Time zones named: CT/MT/PT`、Schedule 如 `Eastern Time (ET) · Weekends not stated` / `Multiple time zones (MST/PST) · ...`；详情新增 `Residence time zones named`、`Work time zone (parsed)`、`Shift time zone named`、`Shift window (original)`。
- `questionsFor`：有居住时区文本时生成含 `CT/MT/PT` 与班次时区的确认问句；经验为 `see_requirements` 时生成 `experience_paths` 问句。
- `stateMatches()` / `allowedStatesFor()` 未改，保持 fail-closed（CA/TX 仍 100% 排除 R3831/R3832）。

### P1-03 静态页付款反馈（`site/build.py`）
- `page_thanks()`：标题 `Playbook Delivery Help | Compact Index`，中性交付帮助文案（“if your payment was successful, check the receipt email from Creem …”），垃圾邮件/垃圾箱/推广标签排查、支持邮箱、订单号、`/terms/#refund-policy` 14 天退款政策链接；保留 `noindex,follow`，不进 sitemap。移除 `"Order complete"` 与 `"Thank you — your order is complete."`。
- `/pricing/` `#checkout-thanks`：默认 `hidden`；仅在 `checkout_id` 存在且 `trim()` 后非空时去除 `hidden`；脚本不改 `dataLayer`、不发网络请求；文案同样只含中性交付帮助 + 退款政策链接 + 垃圾邮件/订单号/支持邮箱指引。
- 未把 `checkout_id` 写入 dataLayer 或任何第三方请求；清理约 4188–4250 行的重复退款提示链接（保留 `test_gates.py` 要求的 `"$39 one-time purchase. Board fees are separate. Review what is included and refund terms before purchase."` 连续句）；不改 Creem `$39` 链接与主路径。

### P1-06 只读 PR CI（`.github/workflows/pr-ci.yml`）
- 触发：`pull_request`（branches `[main]`）+ `workflow_dispatch`；权限：顶层与 job 均 `permissions: contents: read`；无 `secrets.`/`vars.` 引用；无部署步骤、无 KV 写。
- 19 个步骤（PyYAML 校验通过）：checkout@v4、setup-python@v5（3.13）、setup-node@v4（22）、`pip install curl_cffi beautifulsoup4 lxml pypdf`、`unittest discover -s tools/jobs/tests -t .`、`js_harness.js`、`test_m52_function.js`、`unittest tools.test_policy_freshness`、`test_m53_jobs_seo_prep.py`、`test_v2_a01_thanks_pricing.py`、`test_data_gates.py --ci`、以及 `off` 与 `live` 两模式的 `site/build.py` → `production_commerce_gate.py site/dist` → `test_gates.py` → `check_links.py`。
- env 仅公开常量（公开 `$39` URL、DOI URL、4 个 SAME_AS URL、`COMPACT_RELEASE_BUILD=1`、`COMPACT_PRODUCTION_RELEASE=1`）。`deploy.yml` 未改。

## 3. TDD 红灯 → 绿灯

| 阶段 | 命令/证据 | 结果 |
| --- | --- | --- |
| 红灯（改前） | `node tools/jobs/tests/js_harness.js`（含 J23–J30 新用例） | exit 2，`TypeError: RN.timezoneInfo is not a function` |
| 红灯（改前分类，`.tmp/v2-a01-verify/red-classification.txt`） | 旧逻辑实跑 | R81739/R81484/`18 months`/`two years` → `exp=not_stated`；`OR paths` → `exp=y2_4`；R3832 → `tz=other`；R3831 → `tz=multiple`；`Connecticut (CT)` → `tz=other` |
| 绿灯 | `node tools/jobs/tests/js_harness.js` | **30/30 passed**（`all_passed: true`），J01–J22 未削弱 |
| 绿灯 | `python -B -X utf8 tools/test_v2_a01_thanks_pricing.py` | **4/4 OK** |

## 4. 生产 41 条快照前后分类差异

快照：`https://compactindex.com/api/jobs/remote-rn` 只读抓取 → `.tmp/v2-a01-verify/live-41-snapshot.json`（`total=41`、`employer_count=12`、`generated_at=2026-12-21T01:48:53Z`、80,147 bytes）。before 脚本 = `git show f38e389f:site/static/jobs/remote-rn.js`，after = 当前工作区。

### 4.1 分布

| 维度/桶 | before | after | 变化 |
| --- | ---: | ---: | --- |
| exp `le1` | 1 | 1 | — |
| exp `y2_4` | 31 | 32 | +R81739 +R81484 −J289852 |
| exp `y5plus` | 6 | 6 | — |
| exp `see_requirements` | 0 | 1 | +J289852 |
| exp `not_stated` | 3 | 1 | −R81739 −R81484 |
| tz `eastern` | 8 | 9 | +R3832（主桶）；筛选项 8→11（+1679190 +1679573 +R3832） |
| tz `central` | 3 | 3 | 筛选 3→5（+1679190 +1679573） |
| tz `mountain` | 0 | 0 | 筛选 0→2（+JR212506 +R3831） |
| tz `pacific` | 3 | 3 | 筛选 3→5（+JR212506 +R3831） |
| tz `multiple` | 4 | 4 | 筛选 4→4 |
| tz `other` | 2 | 1 | 筛选 2→1（−R3832） |
| tz `not_stated` | 21 | 21 | — |
| 居住州筛选 CA | 0 | 0 | 无变化（R3831/R3832 仍排除） |
| 居住州筛选 TX | 9 | 9 | 无变化（R3831/R3832 仍排除） |

> `tz` 各筛选项计数之和为 58（>41），因多时区岗位可被多个时区筛选项命中（刻意设计，与“选 mountain 能看到 R3831”一致）。

### 4.2 变化记录（11 条，全量 41 条中其余 30 条零差异）

| ID | 雇主 | 变更 |
| --- | --- | --- |
| **R81739** | Sedgwick | `exp: not_stated → y2_4`（原文 `two (2) years`）；卡片 Experience `2–4 years`，详情 `Minimum years stated 2 years (as stated in the posting)`；exp 筛选 `y2_4` 命中 |
| **R81484** | Sedgwick | `exp: not_stated → y2_4`；卡片/详情同 R81739 |
| **R3832** | Devoted Health | `tz: other → eastern`；`buckets=["eastern"]`、`residenceText="CT/MT/PT"`、`shiftText="ET"`、`shiftWindow="Monday-Friday 10am-6:30pm or 10:30am-7pm ET"`；卡片 Schedule `Eastern Time (ET) · Weekends not stated`、Residency `Restricted by time zone — confirm with employer | Time zones named: CT/MT/PT`；仅 `eastern` 命中，不误算 4 个工作时段；问句含 CT/MT/PT 与 ET |
| **R3831** | Devoted Health | `tz` 主桶仍 `multiple`，`buckets=["mountain","pacific"]`、`shiftText="MST/PST"`、`shiftWindow="Monday-Friday 8:30-5:00 MST/PST"`；`mountain`/`pacific`/`multiple` 均命中，`eastern`/`central` 不命中；卡片 Schedule `Multiple time zones (MST/PST) · Weekends not stated`、Residency 同上；问句含 CT/MT/PT 与 MST/PST |
| J289852 | Highmark Health | `exp: y2_4 → see_requirements`（复杂 OR 路径）；新增 `experience_paths` 问句 |
| 1679190 | Centene | Schedule 文案 `Eastern or Central Time → Multiple time zones (Eastern/Central)`；`buckets=["eastern","central"]`；筛选新增命中 eastern/central |
| 1679573 | Centene | Schedule 文案 `CST/EST → Multiple time zones (CST/EST)`；`buckets=["central","eastern"]`；筛选新增命中 central/eastern |
| 1678427 | Centene | Schedule 文案 `EST → Eastern Time (EST)` |
| JR212506 | Elevance Health | Schedule 文案 `MST and PST preferred → Multiple time zones (MST/PST)`；筛选新增命中 mountain/pacific |
| R81335 | Sedgwick | 仅问句变更（经验仍 `not_stated`） |
| bdcd833a-ef6d-42ac-8d89-d874cfdeda5b | Included Health | Schedule 文案 `Local hours → Other time-zone wording`（桶仍 `other`） |

## 5. P1-03 支付反馈状态矩阵实测

`/thanks/` 与 `/pricing/`（真实 Chrome + Node `URLSearchParams` 单测双重验证）：

| 场景 | URL / 触发 | `#checkout-thanks` 状态 | 文案断言 |
| --- | --- | --- | --- |
| 无参数 | `/pricing/` | `hidden=true`，不可见 | — |
| 无关参数 | `/pricing/?foo=bar` | `hidden=true` | — |
| 空 `checkout_id` | `/pricing/?checkout_id=` | `hidden=true` | — |
| 纯空白 `checkout_id` | `/pricing/?checkout_id=%20%20` | `hidden=true` | — |
| 非空 `checkout_id` | `/pricing/?checkout_id=test_chk_123` | `hidden=false`，可见 | 含 “if your payment was successful”、Creem 收据邮件、spam/junk/promotions、订单号、支持邮箱、`/terms/#refund-policy`；无 “Order complete” / “your order is complete” |
| 重复返回 | `/pricing/?checkout_id=test_chk_123&run=2` | `hidden=false`，同上 | 同上，无状态累积/降级 |
| 移动端 | `/pricing/?checkout_id=test_chk_123&m=1`（390×844） | 可见，无横向溢出（390≤390） | 同上 |
| 带前后空格 | `?checkout_id=%20test_chk_123%20` | `hidden=false`（先 `trim()`） | — |
| `/thanks/` | `/thanks/` | 无 `#checkout-thanks`；页面独立帮助页 | title `Playbook Delivery Help | Compact Index`、`robots noindex,follow`、含 “if your payment was successful”、Creem 收据、spam、订单号、退款政策链接；无 “Order complete” |

泄漏检查（实测）：`dataLayer` 无 `checkout_id`（`dataLayerHasCheckout=False`）；`funnel` 相关请求无 `checkout_id`；页面外域请求仅有既有 Findly 徽章 `https://findly.tools/badges/findly-tools-badge-light.svg`，不含 `checkout_id`。

## 6. 真实 Chrome 复验

- 浏览器：本机 Chrome **158.0.8127.37**，CDP/Node 22，headless=new；本地只读服务 `127.0.0.1:8792` 托管最新 live `site/dist` + 同源 `/api/jobs/remote-rn` 映射 41 条快照（`apiHits=2`）。
- 结果：**87/87 断言 PASSED**（`passed: true`，`errors: []`）。
- 桌面 1440×900：`Showing 41 of 41 verified openings`，41 卡 / 12 雇主；`docScrollWidth 1425 ≤ 1440`；筛选项计数 exp `le1 1 / y2_4 32 / y5plus 6 / see_requirements 1 / not_stated 1`，tz `eastern 11 / central 5 / mountain 2 / pacific 5 / multiple 4 / other 1 / not_stated 21`，residence `required_in_state 8 / restricted_states 8 / restricted_to_posting_locations 3 / restricted_time_zones 2 / not_stated 20`；exp `y2_4` → 32 卡（含 R81739/R81484，不含 J289852/R81335）；tz `eastern` → 11（含 R3832，不含 R3831）；`mountain` → 2（含 R3831，不含 R3832）；`pacific` → 5（含 R3831）；`multiple` → 4（含 R3831）；state CA → 0、TX → 9（均排除 R3831/R3832）。
- R3832 详情展开（`hidden=false`，无内部字段泄漏）：`Residence time zones named CT/MT/PT`、`Work time zone (parsed) Eastern Time (ET)`、`Shift time zone named ET`、`Shift window (original) Monday-Friday 10am-6:30pm or 10:30am-7pm ET`、`Residence wording (original) …` 原文完整；R81739/R81484 详情 `Experience category 2–4 years`，R81739 `Minimum years stated 2 years (as stated in the posting)`。
- 移动 390×844 DPR2：41 卡；无横向溢出（390≤390，交互后仍 390）；Filters 面板真实点开 `is-open`；exp `y2_4` → 32 含 R81739/R81484；tz `eastern` → 11 含 R3832；`mountain` → 2 含 R3831；`pacific` → 5 含 R3831；CA → 0、TX → 9 均排除 R3831/R3832；Clear all → 41。
- 双端控制台/页面/网络：`consoleErrors`、`pageerror`、`Log error`、HTTP≥400、`loadingFailed` 全为 `[]`（0）。
- `/thanks/` 与 `/pricing/` 状态矩阵如上节，桌面与移动均无错误、无溢出。

### 截图清单（`.tmp/v2-a01-verify/`，gitignored，未入库）

| 文件 | 尺寸 | 字节 |
| --- | --- | ---: |
| `desktop-rn-top.png` | 1440×900 | 104,359 |
| `desktop-rn-r3832-detail.png` | 1200×1943 | 225,926 |
| `desktop-rn-exp-y2-4.png` | 1440×900 | 126,366 |
| `desktop-rn-tz-mountain.png` | 1440×900 | 127,903 |
| `mobile-rn-top.png` | 780×1688 | 171,223 |
| `mobile-rn-cards.png` | 780×1688 | 148,927 |
| `mobile-rn-filters.png` | 780×1688 | 126,584 |
| `desktop-thanks.png` | 1440×900 | 96,187 |
| `desktop-pricing-checkout.png` | 1440×900 | 120,470 |
| `mobile-pricing-checkout.png` | 780×1688 | 255,286 |

## 7. 全量单测与三模式门禁

### 7.1 单测（全部 exit 0）

| 套件 | 结果 |
| --- | --- |
| `python -B -X utf8 -m unittest discover -s tools/jobs/tests -t .` | **211 tests OK**（未跑 `run_all.py`，未改写 `M5.1.1-Test-Results.json`） |
| `node tools/jobs/tests/js_harness.js` | **30/30 passed** |
| `node tools/jobs/tests/test_m52_function.js` | **18/18 passed** |
| `python -B -X utf8 -m unittest tools.test_policy_freshness` | **11 tests OK** |
| `python -B -X utf8 tools/test_m53_jobs_seo_prep.py` | **6 tests OK** |
| `python -B -X utf8 tools/test_v2_a01_thanks_pricing.py` | **4 tests OK** |

### 7.2 三模式门禁（严格串行单脚本 `.tmp/v2-a01-verify/run_gates.sh`，`OVERALL_EXIT=0`）

环境变量对齐 `deploy.yml`：公开 `$39` URL、DOI URL、4 个 SAME_AS URL、`COMPACT_RELEASE_BUILD=1`、`COMPACT_PRODUCTION_RELEASE=1`、`COMPACT_JOBS_MODE=off|sample|live`。

| 模式 | 步骤 | 结果 |
| --- | --- | --- |
| off | build（html 376、`jobs.mode=off`）→ commerce gate → data gates → test_gates → check_links | 5 步全 exit 0；`test_gates` 32 tests OK；check_links PASS |
| sample | 同上（html 377、`jobs.mode=sample`） | 5 步全 exit 0；`test_gates` 32 tests OK；check_links PASS |
| live | build（html 377、`jobs.mode=live`）→ commerce gate → data gates → test_gates → check_links → build_release_bundle（28 files）→ build_playbook_product（zip 30,647 bytes）→ test_release_gates（6 tests OK）→ test_playbook_gates（7 tests OK） | 9 步全 exit 0；`test_gates` 32 tests OK；check_links PASS |

最终 `site/dist` 为最新 live 构建：`/jobs/remote-rn/` `noindex,follow`；`/assets/remote-rn.js` 含 `restricted_time_zones`、`See employer requirements`、`timezoneOptions`；sitemap **374** 条，无 `/thanks/`、无 `/jobs/`；`/thanks/` 无 `order complete`、含 `if your payment was successful`；`/pricing/` `#checkout-thanks hidden`，无 `order complete` / `your order is complete`。未放宽任何门禁断言。

### 7.3 `pr-ci.yml` 校验

PyYAML 解析通过：顶层 keys `name/on/permissions/concurrency/jobs`；`permissions: contents: read`；19 steps；无 `secrets.`/`vars.` 引用（`has_secrets False`）；无部署/发布/KV 写步骤；`deploy.yml` 未改。

## 8. 未测 / NOT TESTED 声明

- **真实付款、真实 Creem 回调/收据邮件、真实下载链接**：NOT TESTED（未触发任何真实交易）。
- **`pr-ci.yml` 在 GitHub 上实际运行**：NOT TESTED（仅本地 YAML 语法/步骤/env/权限静态校验；未 push）。
- **生产部署与生产 KV**：NOT TESTED（未 push、未 merge、未部署、未写 KV）。
- **VPS 迁移/SSH**：NOT TESTED；`\CompactIndex\JobsDailySync` 仍 Disabled；`data/jobs/locks` 0 文件。
- **P1-04 `funnel.js` 改造**：未纳入本单，留给 V2-A02；`site/static/funnel.js` 未触碰。
- **A21**：保持 **WAIVED / NOT TESTED (owner decision 2026-12-19)**，未执行、未写成 PASS。

## 9. 补记：PR #2 干净克隆单测修复（2026-12-21）

- PR #2 首次 `pr-ci.yml` 运行（run `50720518979`）在第 6 步 `Jobs Python unit tests` 失败：既有用例 `tools/jobs/tests/test_m2_residence.py::test_real_snapshot_structured_residence_counts_and_examples` 硬读本地 gitignored 快照 `data/jobs/published/remote-rn.json`，GitHub Actions 全新 clone 无该文件（`FileNotFoundError`，211 tests / 1 error）。未改业务代码、未改 `pr-ci.yml`、未提交任何运行期数据。
- 修复（仅 `tools/jobs/tests/test_m2_residence.py`）：该用例首行增加 `if not os.path.exists(PUBLISHED): self.skipTest("local gitignored published snapshot not present in clean checkout")`，本地快照存在时全部既有断言原样保留；新增纯内存夹具用例 `test_clean_checkout_structured_residence_fixture_patterns`（仅 `publish.public_job(make_record(...))`，不读磁盘、不含隐私原文），断言 all_us_except（35 允许 / 16 排除）、WA Seattle commuting（`["WA"]` + 限制说明）、CA/NV posted office locations（`["CA","NV"]`）、nlc_states（40 州不含 CA）、restricted_time_zones（`ambiguous` / `unknown` / `[]`）及 5 组 `publish.validate_payload == []`。
- 本地与模拟干净克隆：`unittest tools.jobs.tests.test_m2_residence` **26/26 OK**（真实快照用例实际运行、未跳过）；`unittest discover -s tools/jobs/tests -t .` **212/212 OK**；临时把模块属性 `test_m2_residence.PUBLISHED` 指向不存在路径运行该测试类 → 5 tests，1 skipped（仅 `test_real_snapshot_...`，原因 `local gitignored published snapshot not present in clean checkout`），`test_clean_checkout_structured_residence_fixture_patterns` 正常执行 OK，exit 0。
- 本次修复提交推送至 `feature/v2-a01-filters-thanks-ci` 更新 PR #2，由新一轮 `pr-ci.yml`（19 步）实测验证；绿灯后的合流与生产部署结果见最终回报。
