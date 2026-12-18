# M5.1.1 收尾：Windows 运行锁修复与完整招聘更新周期验证

日期：2026-12-18
范围：仅记录 M5.1.1 归档阶段完成的 Windows 运行锁修复，以及 M1 期间补充的真实完整招聘更新周期运行证据。未改动招聘业务规则、未部署、未 push 到 main、未启用生产定时、未改支付/商品。

## 一、Windows 运行锁修复

### 1. 问题

`tools/jobs/run_cycle.py` 的统一周期入口使用 `O_CREAT | O_EXCL` 锁文件防止并发运行，锁文件中记录 `pid`、`host`、`run_id`、`started_at`、`token`。判断持锁进程是否仍存活时，原实现直接调用 `os.kill(pid, 0)`。在 Windows 上该调用并不可靠：`os.kill(pid, 0)` 可能向目标进程投递 `CTRL_C_EVENT` / `CTRL_BREAK_EVENT` 或对非本进程组的 PID 抛出异常，既可能误伤其他进程，也可能把存活进程误判为已退出而回收有效锁。

### 2. 修复（已提交在 `924851d`）

`_pid_alive(pid)` 按平台分支：

- **Windows**：通过 `ctypes` 调用 `kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)` 获取句柄，再用 `GetExitCodeProcess` 读取退出码，等于 `STILL_ACTIVE (259)` 视为存活，否则视为已退出；`OpenProcess` 失败且 `GetLastError == ERROR_ACCESS_DENIED (5)` 时仍视为存活（进程存在但无权限查询）；`CloseHandle` 在 `finally` 中释放。全程不发送任何信号。
- **POSIX**：保留 `os.kill(pid, 0)`，异常即视为不存在。

锁回收逻辑保持不变：同主机 + PID 已退出 → 可回收；锁文件损坏或超龄（`lock_stale_seconds` / `run_timeout_seconds`，下限 30s）→ 可回收；释放锁必须携带本次运行的 `token`。

### 3. 验证

- 运行锁相关测试（`tools/jobs/tests/test_m511_cycle.py`，均在 Windows 本机执行通过）：
  - `RunLockTests.test_active_lock_blocks_and_release_requires_token`
  - `RunLockTests.test_stale_lock_recovered_by_age_corrupt_and_dead_pid`（含 `pid=999999` 的死进程锁回收）
  - `CycleExecutionTests.test_timeout_skips_publish_and_releases_lock`
  - `CycleExecutionTests.test_cycle_error_releases_lock_and_logs_error`
  - `test_C02_running_cycle_blocks_second_trigger_no_early_publish`
- 全套招聘测试在 Windows 上重跑：**118 项 Python 全通过 + 17 项 JS 全通过**（见 `M1-Test-Results.json` 的 `jobs_python` / `jobs_js`，日志 `.tmp/m1-regress/jobs_py.log`、`jobs_js.log`）。
- 真实周期运行（下节）在 Windows 上成功获取并释放锁（`lock.acquired=true`，`recovered_stale=false`），未出现锁残留。

## 二、完整招聘更新周期真实运行证据

- 命令：`python -B -X utf8 -m tools.jobs.run_cycle --run-id m1-fullcycle-01`
- 日志：`data/jobs/logs/cycle-m1-fullcycle-01.json`（37,783 字节，含逐步日志与逐条核验明细）、`data/jobs/logs/cycle-m1-fullcycle-01.log`、`data/jobs/logs/quality-m1-fullcycle-01.json`
- 说明：`data/jobs/logs/` 为 `.gitignore` 忽略的本地运行产物（可由命令复现），原始日志保留在工作区；关键统计如下。

| 项目 | 结果 |
|---|---|
| run_id / 状态 | `m1-fullcycle-01` / `ok` |
| 开始 / 结束（UTC） | 2026-12-18T04:30:03Z / 2026-12-18T04:41:02Z |
| 总耗时 | 659.55 s |
| 运行锁 | `acquired=true`，`recovered_stale=false` |
| HTTP 请求 | 141 次；HTTP 429 = 0；HTTP 403 = 0；网络错误 = 0 |
| 步骤 | load 0.03s → discover 138.02s → reverify 519.85s → persist 0.56s → revocations 0.01s → quality 0.40s → publish 0.66s，全部 `ok` |
| 增量发现 | 8 个可自动发现源；列出 474 条；新增 4 条（全部为 rejected：不符合远程 RN 范围/字段规则）；已存在 470 条；错误 0 |
| 重新核验 | 检查 47 条 → verified 38 / pending 6 / expired 2 / closed 1 |
| store 状态 | 492 条：verified 38 / pending 84 / closed 1 / expired 2 / rejected 367 |
| 发布 | `total=38`、`employer_count=10`、`ok=true`、`error=null` |
| 质量检查 | `critical_issue_count=0`；`issues=2` 均为 `source_manual_only`（acentra、newport 连续 3 次失败，`official_http_None`，已降级为仅人工来源）；`source_degraded=[]` |
| 有效雇主集中度 | 最大雇主 centene 18/38 = 47.37%（≤60%） |

发现源明细（列出 / 新增 / 已存在 / HTTP）：centene 72/0/72/200、cvs 62/1/61/200、elevance 51/0/51/200、highmark 79/3/76/200、includedhealth 24/0/24/200、magellan 15/0/15/200、oscar 166/0/166/200、pointc 5/0/5/200；manual_only 源（corvel、imagine360、newyorklife、uhg）本轮不抓取。

本轮 47 条核验中的非 verified 明细：

| job_key | 结果 | 原因 |
|---|---|---|
| acentra:9321 | pending | `manual_only_source`（跳过） |
| newport:21486 | pending | `manual_only_source`（跳过） |
| centene:1678861 | pending | `license_condition_conflict`、`schema_invalid` |
| centene:1680106 | pending | `rn_evidence_not_qualification`、`license_condition_conflict`、`schema_invalid` |
| corvel:corvel-TELEP012169 | pending | `apply_flow_unconfirmed`、`apply_identity_mismatch` |
| newyorklife:nyl-44702261 | pending | `apply_flow_unconfirmed` |
| elevance:JR213408 | expired | `posting_expired` |
| elevance:JR213722 | expired | `posting_expired` |
| uhg:104387978656 | closed | 官方页 404（`official_source_unverified`、`official_identity_mismatch` 等 7 项原因） |

## 三、与 M1 的边界

- 以上均为本地运行，未部署生产、未开启自动调度、未推送 main。
- 招聘数据仅用于本地 `sample` / `live` 预览验证；首页默认构建仍为 `off`，不输出任何招聘内容。
- M2 独立招聘页、筛选、返回状态恢复与搜索开关不在本轮范围。
