# M2 筛选矩阵与真实数据验证

- 分支：`feature/v2-remote-rn-jobs`（基线 `e8dfaf2`）
- 数据：`data/jobs/published/remote-rn.json`（真实 38 条 verified 岗位 / 10 家雇主，`generated_at=2026-12-18T07:21:06Z`）
- 计算来源：`site/static/jobs/remote-rn.js` 导出的纯函数（Node harness `tools/test_m2_jobs_js.js` 直接加载真实数据与 NLC 40 个 active 成员州）；浏览器端由真实 Chrome 复核

## 1. 规则

1. **同字段多选 OR**：`license`、`tz`、`weekend`、`role`、`exp`、`residence`、`specialty`、`employer` 各组内任一选中值匹配即通过。
2. **跨字段 AND**：搜索、执照、时区、周末、角色、经验、居住、州、专科、雇主之间同时满足。
3. **桶互斥**：执照（required / accepted / preferred / not_accepted / unclear / conflict）、周末（required / no_weekends / not_stated）、经验（le1 / y2_4 / y5plus / not_stated）、居住（required_in_state / restricted_states / restricted_to_posting_locations / not_stated）均为互斥分类，每条岗位只落入一个桶。
4. **未知不误匹配**：未知（空 / `not stated` / `unknown` / `n/a`）只落入 `not_stated`/`unclear` 桶，不会被任何硬性筛选（如「Weekends required」「Compact accepted」「某州」）匹配；只有显式选择 `Not stated` 才返回未知岗位。
5. **无有效数据选项不展示**：所有复选框组由 `buildFilterOptions` 按真实计数生成，仅输出计数 >0 的值；组内计数之和 = 38。州下拉为 51 个辖区全量列表（用户可查询本州；AK/HI 当前 0 条时进入空结果状态并可一键清空）。
6. **州筛选**：`stateMatches` 仅匹配雇主公开的居住/州范围（`allowedStatesFor`）：显式州代码、`All U.S. states except …`（排除法）、NLC 成员州（40 个 active 成员州，来源 `data/compact-states.json`）；`not_stated` 不匹配任何州；`location_label` 不参与州匹配。结果不输出个人资格判断。
7. **搜索**：仅匹配职位名 + 雇主名（大小写不敏感，输入截断 80 字符），不搜索引文、地点或未公开字段。
8. **排序**：默认 `Recently verified`（`last_verified_at` 倒序 → 同时间 `posted_at` 倒序 → 未知日期排后 → `employer_id|source_job_id` 稳定排序）；`Newest posted`（`posted_at` 倒序 → 同日期 `last_verified_at` 倒序 → 未知排后）；不改动原数组；不把核验时间当发布日期。

## 2. 执照筛选（互斥桶）

| 选项 | 桶 | 真实数量 | 说明 |
|---|---|---|---|
| Compact required | `required` | 4 | 雇主明确要求 Compact/多州执照 |
| Compact accepted | `accepted` | 21 | 接受 Compact（不含 preferred） |
| Compact preferred | `preferred` | 2 | `centene:1676761`（内部 accepted + preferred）、`elevance:JR212506`（内部 unclear + preferred） |
| Compact not accepted | `not_accepted` | 0 | 不展示 |
| Compact wording unclear | `unclear` | 11 | 措辞未明确 |
| Verify with employer (conflicting wording) | `conflict` | 0 | 不展示；合成冲突场景由测试覆盖 |

- 内部 `compact_rule` 分布：accepted 22 / unclear 12 / required 4；`compact_preferred=true` 2 条；`conflict` 0 条。前端互斥桶把 2 条 preferred 从 accepted/unclear 中分离：22−1=21、12−1=11。
- 反例：`Compact accepted` 不包含 `1676761` 与 `JR212506`；`Compact required` 不包含 preferred 或 accepted；preferred 标签为 `Compact license preferred`，详情显示「Yes — preferred, not required」，从不显示为 required。

## 3. 周末筛选（互斥桶）

| 选项 | 桶 | 真实数量 |
|---|---|---|
| Weekend availability required | `required` | 10 |
| No weekends required (stated in the posting) | `no_weekends`（存储 `explicitly_free`） | 1（`cvs:R1121198`） |
| Not stated | `not_stated`（存储 `unclear`） | 27 |

- 反例：`No weekends required` 仅返回明确措辞的 1 条，不混入 27 条 Not stated；`Weekend availability required` 仅 10 条。
- 组合验证：accepted∧weekend required=8；preferred∧weekend required=1；unclear∧weekend required=1；required∧weekend required=0（8+1+1+0=10）。

## 4. 时区筛选

| 选项 | 桶 | 真实数量 |
|---|---|---|
| Eastern Time | `eastern` | 5 |
| Central Time | `central` | 5 |
| Pacific Time | `pacific` | 4 |
| Multiple time zones | `multiple` | 4 |
| Other / not listed | `other` | 1 |
| Not stated | `not_stated` | 19 |
| Mountain Time | `mountain` | 0（不展示） |

- 桶识别基于 `work_timezone` 原文中的 eastern/est/edt、central/cst/cdt、mountain/mst/mdt、pacific/pst/pdt；命中 0 个→other，命中 >1 个→multiple；未知→not_stated。

## 5. 角色与经验

| 组 | 选项 | 数量 |
|---|---|---|
| Role category | Case management | 21 |
| | Utilization review | 16 |
| | Telephone triage | 1 |
| Experience | 1 year or less (`le1`) | 2 |
| | 2–4 years (`y2_4`) | 30 |
| | 5 or more years (`y5plus`) | 6 |
| | Not stated | 0（不展示） |

- 经验由 `required_experience` 原文解析（`minYears` 取最高年限下界）：`2–4 years`→2、`5+ years`→5、无年数→null；未知不匹配任何数值筛选。
- 反例（合成数据，R16）：无经验文本的岗位不匹配 le1/y2_4/y5plus；`minYears` 不猜测。

## 6. 居住要求与州筛选

| 选项 | 桶 | 真实数量 |
|---|---|---|
| Must live in a listed state | `required_in_state` | 13 |
| Restricted to listed states | `restricted_states` | 6 |
| Restricted to posting locations | `restricted_to_posting_locations` | 4 |
| Not stated | `not_stated` | 15 |

州匹配模式（`allowedStatesFor`）：

| 模式 | 岗位数 | 示例 | 匹配范围 |
|---|---|---|---|
| `explicit` | 17（required_in_state 13 + restricted_to_posting_locations 4） | `magellan:R00000071650`（LA） | 仅列出的州代码 |
| `all_except` | 3（Oscar Health，restricted_states） | `oscar:8380048`（`All U.S. states except …`，排除 9 个辖区 → 42 个） | 全部 51 辖区减去排除列表 |
| `nlc` | 3（Imagine360 `Triage RN`、Included Health 2 条，restricted_states） | `imagine360-1919284` | NLC 40 个 active 成员州 |
| `none` | 15（全部 not_stated） | — | 不匹配任何州 |

- 州筛选真实计数（节选）：LA 8、TX 8、GA 8、IN 8、MO 9、AZ 7、FL 7、OH 7、TN 7、UT 7、WA 7、AL 6、AR 6、CO 6、CT 6、ID 6、IA 6、KS 6、KY 6、ME 6、MD 6、MS 6、NE 6、NH 6、NJ 6、NM 6、NC 6、PA 6、RI 6、SC 6、SD 6、VT 6、VA 6、WI 6、CA 4、NV 4、NY 4、OK 4、DE 3、DC 3、IL 3、MA 3、MI 3、MN 3、MT 3、ND 3、OR 3、WV 3、WY 3；AK 0、HI 0（选中后进入空结果状态，可清空恢复）。
- 反例：`not_stated` 的 15 条不匹配任何州（R05）；`location_label`（如 `Remote-TX`）不推断居住要求（R06）；NLC 成员州匹配不等于雇主接受 Compact（页面与查询器均不输出资格判断）；真实浏览器 `role=case_management&state=LA` → 4 条（`cvs:R1094958`、`magellan:R00000071650`、Included Health 2 条）。

## 7. 专科与雇主

- 专科 21 个真实值（仅展示计数 >0）：`Behavioral health utilization review` 11、`Case management` 4、`Telephonic case management` 3、`Adult care management (telephonic/video)` 2、`Concurrent review` 2，其余 16 个值各 1。
- 雇主 10 家（降序/字母序按名称排序展示）：Centene Corporation 18（47.4%）、Elevance Health 4、UnitedHealth Group 4、CVS Health 3、Oscar Health 3、Included Health 2、Highmark Health 1、Imagine360 1、Magellan Health 1、Point C 1。

## 8. 组合与搜索验证（真实浏览器 + Node）

| 条件 | 预期 | 实测 | 证据 |
|---|---|---|---|
| `?license=accepted` | 21 | 21 | `filter_license_accepted`；Node R08 |
| `?license=accepted&weekend=required` | 8 | 8 | `filter_accepted_and_weekend` |
| `?license=accepted&tz=central&weekend=required` | 2 | 2（Utilization Review Clinician - Behavioral Health ×2） | `filter_combination`、`filter-combination.png` |
| `?role=case_management` | 21 | 21 | `filter_role_case_management` |
| `?role=case_management&state=LA` | 4 | 4 | `filter_role_and_state_LA` |
| `?q=triage` | 1（Triage RN） | 1 | `search_triage` |
| `?q=zzzz-nope` | 0 + 空结果状态 | 0，标题「No openings match these filters.」 | `no_results`、`no-results.png` |
| 清空全部 | 38 | 38，chips 清空，URL 回 `/jobs/remote-rn/` | `filter_clear_all`、`no_results_recovered` |
| 删除单个 chip（weekend） | 2（accepted+central） | 2 | `filter_remove_chip` |
| `?sort=posted` | 首卡 `R00000071650` | 首卡 `R00000071650` | `sort_posted` |
| 默认排序 | 首卡 `104451018096` | 首卡 `104451018096` | `sort_verified_first` |
| `?license=hacked&state=zz&sort=evil&q=` | 忽略无效值，38 | 38，无 chips | `invalid_url_params` |
| `?license=accepted` 返回/回访 | 21 + 滚动恢复 | 21、`scrollY=320` | `view_restore_after_return` |
| 历史 back/forward | 8→21→8 + 滚动 380 | 一致 | `history_*` |
| Node 单选项暴力比对 | 全部一致 | 每项一致、并集=38 | R15 |
| Node 未知/优先反例 | 不满足硬筛选 | 通过 | R16 |

## 9. 未知值处理对照

| 字段 | 未公开取值 | 前端展示 | 硬筛选是否匹配 | 生成问题 |
|---|---|---|---|---|
| 执照 | `unclear` | Compact wording unclear | 否（不匹配 accepted/required/preferred） | 11 条 license_unclear；2 条 license_preferred |
| 居住 | `not_stated` | Not stated | 否（不匹配任何州） | 15 条 |
| 周末 | `unclear` | Not stated / Weekends not stated | 否（不匹配 required/no_weekends） | 27 条 |
| 时区 | `not stated`/空 | Time zone not stated | 否（不匹配具体时区） | 19 条 |
| 班次 | `not stated`/空 | Not stated | 否 | 13 条 |
| 经验 | 无年数 | Not stated | 否（不匹配数值档） | 无（真实数据 0 条未知） |
| 差旅 | `not stated` | Not stated | 否 | 29 条 |
| 患者州 | `unknown` | Not stated | 否 | 38 条 |
| 薪资 | `unknown` | Not publicly stated by the employer. | 否（不参与筛选） | 6 条 |

问题分布（真实 38 条）：patient_states 38、travel 29、weekend 27、timezone 19、residence 15、shift 13、license_unclear 11、salary 6、license_preferred 2；每个岗位生成 2–8 个问题，无 0 问题岗位。
