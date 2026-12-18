# M4 商业保护验收（A15–A16）

- 生成时间：2026-12-18T15:11:11Z；分支 `feature/v2-release-candidate` HEAD `2f265d83bc55737ebb83ef21b23faa24823d76d1`。
- 范围：仅本地构建与文本/链接检查；**未执行真实支付、订单、邮件、下载或生产支付配置修改**。生产 checkout 链接由 Actions secret/vars 提供，本轮不读取、不写入。
- 结论：🟢 本地自测通过（P0=0）；独立验收待复核。

## 1. 商品与价格配置（`data/site.json`）

| 商品 | 价格/计费 | 状态 | 说明 |
|---|---|---|---|
| State-to-State Licensure Playbook | `$39` 一次性 | `live` | 唯一在售商品；入口由 `COMPACT_CHECKOUT_PLAYBOOK_URL` 提供（https 校验，Creem 外部托管结账） |
| Compact Change Alerts | `$99` 年度 | `not_offered_at_launch` | 未上线；`$19` 招聘收费提醒**未创建、未开放、未展示** |
| Team Data Pilot | `$199–$499/月` | `pilot_by_inquiry` | 仅联系邮箱入口，无自助付款 |

## 2. 配置矩阵（本地隔离构建，不触碰生产）

| 场景 | 说明 | $39 文本 | $19 文本 | Playbook CTA | 禁用占位 | Alerts 链接 |
|---|---|---|---|---|---|---|
| valid | 有效 https checkout 配置 | True | False | Get the Playbook — $39 &nearr; → https://creem.io/test-m4/playbook-checkout | False | False |
| missing | 缺少配置（空） | True | False | — | True | False |
| invalid_http | 无效配置：http:// | True | False | — | True | False |
| invalid_js | 无效配置：javascript: | True | False | — | True | False |
| alerts_env_only | 有效 Playbook + 旧 Alerts 环境变量同时存在 | True | False | Get the Playbook — $39 &nearr; → https://creem.io/test-m4/playbook-checkout | False | False |

- 有效配置：唯一 CTA 为 `Get the Playbook — $39` → `https://creem.io/test-m4/playbook-checkout`（`target="_blank" rel="noopener"`）；无 `$19`、无 Alerts 入口。
- 缺配置 / 无效配置（http、javascript:）：安全降级为禁用占位 `Purchase temporarily unavailable`，不跳错商品、不生成无效外链。
- 旧 Alerts 环境变量有值时：页面不出现 `$19`/Alerts 测试链接，配置被忽略（`not_offered_at_launch`）。
- 三模式 pricing 页面 `has_39=true`、`has_19=false`、`$0` 免费方案在、退款说明与 `support@compactindex.com` 在；模式差异仅来自全局 header/footer 的招聘入口，不改价格/商品内容（M3 已详述）。

## 3. 免费与付费边界

| 检查 | off | sample | live | 结果 |
|---|---|---|---|---|
| 查询器表单存在（`data-checker` + home/target） | True | True | True | 🟢 |
| 付费墙/解锁类文案 | `[]` | `[]` | `[]` | 🟢 |
| 免费查询被拦截 | 无 | 无 | 无 | 🟢 |
| 全站 HTML 可见文本 `$19` | 0（`A16-19` 门禁 PASS） | 0 | 0 | 🟢 |

## 4. 7 份公开数据导出与 26 条州级记录（逐文件比较）

基线：`.tmp/v2/M0/snapshot/production-site-dist-run50002354189.zip`（生产 run 50002354189 构建产物，`assets/data/`）。
说明：本地 Windows 构建写 CRLF，生产 CI（Linux）写 LF；M0 报告已记录该平台换行差异。下表同时给出原始字节、LF 归一化与语义比较。

| 文件 | 候选字节 | 原始字节=生产 | LF 归一化=生产 | 语义一致 | 候选 CRLF 行数 |
|---|---|---|---|---|---|
| checker.json | 200184 | 否 | 是 | 是 | 1 |
| compact-states.csv | 137907 | 是 | 是 | 是 | 0 |
| compact-states.jsonl | 219839 | 是 | 是 | 是 | 0 |
| compacts.json | 27513 | 否 | 是 | 是 | 479 |
| datapackage.json | 10954 | 否 | 否 | 是 | 314 |
| endorsements.csv | 37012 | 是 | 是 | 是 | 0 |
| endorsements.json | 55929 | 否 | 是 | 是 | 759 |

- 7 份导出：原始字节相同 3 份；LF 归一化后 6 份完全一致；`datapackage.json` 仅 3 处 `bytes` 统计字段体现 Windows CRLF 磁盘大小（Linux 构建将与生产一致，内容逐字段一致）。**无政策数据变更**。
- `endorsements.json`：`count`=26、records=26；候选与生产记录数均 26，LF 归一化字节一致；26 条州级许可记录未增删。
- 未修改 `data/` 下任何业务数据（`git diff` 无数据文件改动）。

## 5. 支持与交付范围

- `pricing/` 含退款说明、外部结账（Creem as Merchant of Record）、支持邮箱 `support@compactindex.com`、免费政策与工具说明；未出现“本站收集银行卡/收款”类错误表述。
- Playbook 下载/交付物（`distribution/`、`.tmp/playbook-v0.1.0` 既有 gates 7/7 通过，M3 回归与 M4 未改）保持原样；本轮未重新打包或修改商品交付文件。
- 浏览器/截图证据：`docs/M4/screenshots/pricing.png`；静态审计 `.tmp/m4-evidence/checks.json`；文本/链接门禁 `tools/test_gates.py`、`tools/check_links.py`。

## 6. 未测项与边界

- 🟡 未执行真实 Creem 支付、成功页/回调、订单邮件与下载链接网络实测（需站长授权与真实交易环境，本轮明确禁止）。
- 🟡 生产 checkout secret 未在本地读取验证；以“有效/缺失/无效/旧 Alerts”四类本地构建模拟覆盖，配置来源与 Actions 一致（`COMPACT_CHECKOUT_PLAYBOOK_URL`）。
