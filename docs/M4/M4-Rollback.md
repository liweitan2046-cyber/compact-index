# M4 回滚与恢复演练（A19/发布保护）

- 生成时间：2026-12-18T15:11:11Z；演练环境：本地隔离目录 `.tmp/m4-rollback/` 与本地预览服务；**未改生产、未改 DNS、未部署、未执行真实支付/邮件/调度**。
- 演练结果：**全部通过**（8/8 故障检测与恢复 + 2 项模式切换 + 原构建字节级还原 + 证据完整性）。

## 1. 版本与发布物记录

| 项目 | 记录 |
|---|---|
| 当前正式生产部署 | Cloudflare Pages `compact-index`，deployment `b8c4c75b-41ab-48b8-9208-bfad6690a693`（M0 证据 `.tmp/v2/M0/cloudflare-deployment.json`，captured 2026-12-17）；Actions run `50002354189`；来源 `origin/main` `9ba97a3` |
| 当前生产模式 | 旧版主站（`data/site.json jobs.mode=off`）；无 `/jobs/remote-rn/`、无 `$19`、仅 `$39` Playbook |
| 候选分支 / 提交 | `feature/v2-release-candidate` / `2f265d83bc55737ebb83ef21b23faa24823d76d1`（M4 验收代码与文档提交；候选构建源 `9ba97a3` 之后的 M1–M3 合并链） |
| M3 远程分支 | `origin/feature/v2-policy-jobs-integration` @ `a762a17323793727dbb02b488975e109a03287c4`（a762a17，已推送，未合并 main） |
| `origin/main`（本轮未改） | `9ba97a30eb5e9882f27356875104b5aa57a534fc`（9ba97a3） |
| 候选构建 | `docs/M4/release-candidate/compact-index-m4-candidate.zip`，SHA256 `fb4028a20147614d2ea90949be589dea969dc7e29e5e8e933358e5eca92de90a`；manifest 文件 395 个；manifest_sha256 见 `release-candidate/release-manifest.json` |
| 上一版本静态构建 | 本地从 `git archive 9ba97a3` 重建：`prev-dist` 文件数 391，manifest_sha256 `938afc0089ec37df21e395bf2dc988ac03a57013af4915045e14dc822915451f`；首页标题 `Compact Index — Verified U.S. Interstate Licensure Compact Status` |
| 生产保护清单 | `$39` 商品/价格/外部 checkout 配置未改；`$19` 未开放；`jobs.mode=off`；未启用招聘调度；未改 `data/` 业务数据；未合并 main；未部署 |
| 构建配置 | 默认 `data/site.json`（jobs.mode off）；三模式通过 `COMPACT_JOBS_MODE=off/sample/live`、`COMPACT_JOBS_DATA_DIR=data/jobs` 本地构建；生产 checkout 链接由 Actions secret 注入，本地不读取 |

## 2. 8 类故障演练（实际执行）

| 场景 | 注入故障 | 检测命中 | 恢复动作 | 结果 |
|---|---|---|---|---|
| new_homepage_abnormal | index.html replaced by 500 error page | 是 | switch to previous production build (9ba97a3) | 通过 |
| jobs_abnormal | live jobs page corrupted | 是 | close jobs only: rebuild COMPACT_JOBS_MODE=off | 通过 |
| checker_abnormal | checker.js truncated/corrupted | 是 | serve previous production static build | 通过 |
| commerce_path_abnormal | $19 text + http checkout injected on pricing | 是 | restore approved checkout configuration build | 通过 |
| sitemap_abnormal | sitemap emptied | 是 | restore original candidate build sitemap | 通过 |
| wrong_noindex | homepage injected with noindex,follow | 是 | restore original sample build (jobs page noindex, home indexable) | 通过 |
| jobs_mass_invalidation | all published jobs past valid_until (API at 2026-12-20T06:00Z) | 是 | live -> sample (historical examples only) or off | 通过 |
| static_asset_abnormal | assets/site.css missing | 是 | restore original candidate build assets | 通过 |

- 每个场景均先对故障副本运行独立检测器（期望检出失败），再执行恢复动作并用同一检测器确认通过；失败会保留现场（未删除原始证据）。
- 故障副本与恢复动作均在 `.tmp/m4-rollback/`，恢复来源为原始候选构建或 `9ba97a3` 重建构建；未触碰生产。

## 3. 模式切换与还原验证

| 操作 | 实测 | 结果 |
|---|---|---|
| live → sample | 招聘页 200 `noindex,follow`、含 `Historical research examples`、无 `/api/jobs/remote-rn` 引用；查询器配置 `sample` | 🟢 通过 |
| sample → off | `/jobs/remote-rn/` 404、无招聘链接/脚本；sitemap 374 且与 M0 地址集合一致 | 🟢 通过 |
| 恢复原安全构建 | 文件清单逐文件 SHA256 对比：395 文件，`manifest_before == manifest_after`：True | 🟢 通过 |
| 恢复上一版本静态页面（9ba97a3） | 首页 200 且标题为旧版；`/jobs/remote-rn/` 404（旧版无招聘页，不会重新公开任何已关闭岗位）；sitemap 374 | 🟢 通过 |
| 保留撤销记录 / 原始证据 | 演练前后 `published/remote-rn.json`、`store/jobs.json`、`sources.json` SHA256 全部一致：True；`revocations.json` 7 条撤销记录未改；撤销键 `centene:1680106, centene:1678861, uhg:104387978656, elevance:JR213722, elevance:JR213408` 等不在公开 payload | 🟢 通过 |

## 4. 站长可执行回滚说明（上线前/后均适用）

> 原则：回滚只回到**上一版已验收静态构建或关闭招聘功能**，禁止从历史快照恢复 `published/remote-rn.json` 来“复活”已过 TTL 或已撤销岗位（本项目构建产物不含岗位数据，岗位由 API 读取时按 store+ledger+now 过滤，静态回滚不会恢复过期岗位）。

1. **上线前保存恢复点**：记录当前 Cloudflare Pages 生产 deployment ID（当前 `b8c4c75b-41ab-48b8-9208-bfad6690a693`，上线时以实际控制台为准），确认可回滚；保留本文件列出的上一版本 `9ba97a3` 构建。
2. **招聘内容异常（单点关闭，不动其他页面）**：在 Cloudflare Pages 环境变量将 `COMPACT_JOBS_MODE=off`（不设置即默认 off），重新构建部署默认分支；核验 `/jobs/remote-rn/` 返回 404、首页/查询器 0 个 `/jobs/` 链接、sitemap 仍 374。
3. **live 数据异常 / 大面积失效**：先切 `sample`（仅历史样例、无 API）或 `off`；不要回写旧 `remote-rn.json` 快照。核验接口返回空/不可用与查询器不显示入口（本地演练已通过）。
4. **首页/查询器/商品/静态资源异常**：在 Cloudflare Pages Deployments 中 **Rollback** 到上一版本 `9ba97a3` 对应 deployment（或部署本地 `prev-dist` 同内容构建）；核验首页旧标题 200、查询器表单可用、`/pricing/` `$39` 与 checkout 配置不变、sitemap 374。
5. **错误 noindex / sitemap 异常**：回滚到上一构建并检查 374 URL 状态 200、`robots.txt` 允许 `/` 且不拦 `/jobs`、招聘页保持 `noindex,follow` 且不在 sitemap。
6. **回滚后验证清单**：首页 200；`/tools/checker/` 表单可用；`/jobs/remote-rn/` 仅 sample/live 存在且 noindex；`/pricing/` `$39`、无 `$19`；sitemap 374 与基线一致；`data/jobs/store`、`revocations.json` 与 `published/remote-rn.json` 哈希未变；API 不返回过期/撤销岗位。
7. **禁止动作**：不改 DNS、不覆盖生产支付配置、不恢复历史岗位快照、不合并 main、不未经授权开启 `$19` 或调度。

## 5. 回滚限制与风险

- 🟡 真实 Cloudflare Pages 控制台回滚按钮未在本轮执行（只读权限），本说明为可执行步骤；上线前由站长按第 4 节演练一次控制台回滚确认。
- 🟡 生产 checkout secret 未验证；如线上 `$39` 按钮异常，按 M4-Commerce-QA 配置矩阵将 checkout URL 视为配置问题处理，勿改价格/商品。
- 🟡 回滚旧版 `9ba97a3` 会失去 M1–M3 的页面改进与招聘入口，但不会重新公开已关闭岗位（旧版无招聘页/API 静态数据）。
