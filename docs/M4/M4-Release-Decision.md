# M4 发布候选决策（待独立验收）

- 生成时间：2026-12-18T15:08:56Z；分支 `feature/v2-release-candidate` HEAD `8c596c7899c06b6cb906cd688acaa53ffa860e61`；M3 远程 `a762a17323793727dbb02b488975e109a03287c4`；`origin/main` `9ba97a30eb5e9882f27356875104b5aa57a534fc`。
- 发布候选包：`docs/M4/release-candidate/compact-index-m4-candidate.zip`，SHA256 `fb4028a20147614d2ea90949be589dea969dc7e29e5e8e933358e5eca92de90a`。

## 结论

**CONDITIONAL GO（有条件建议进入独立验收/预发布验收；当前不授权生产发布）。**

- 本轮候选代码/构建/文档在 A01–A20 自测与自动化门禁范围内 **P0 未决 = 0**；A08–A12 招聘保护、A13–A14 SEO 索引保护、A15–A16 `$39` 商业保护、A17 隐私扫描、A18 静态与键盘/缩放自测均通过；A19 实验室移动目标达标（LCP ≤2.5s、CLS ≤0.1、招聘不阻塞查询器）；回滚演练 8/8 + 模式切换 + 字节级还原通过。
- 生产保持原状：`data/site.json jobs.mode=off`，未合并 main、未部署、未改 DNS、未改支付、未开放 `$19`、未启用调度；正式站 374 URL 仍 200 且 sitemap/robots/feed 与 M0 字节一致。

## 条件（上线前必须全部满足）

1. **独立验收通过**：由验收人对 `docs/M4/` 19 项材料、候选包、实际分支提交复核，并独立复跑 `python tools/test_m4_release.py` / 关键门禁。
2. **A21 待站长执行**：按 `M4-User-Test.md` 5 人任务表完成并回填；若出现“个人已获许可/历史示例=实时在招/官方机构”误读，按 P0 整改文案并复测。也可由站长书面豁免并留档。
3. **真机/读屏与生产性能补测**：真机（iOS Safari / Android Chrome）与读屏走查、生产 RUM p75 INP ≤200ms 及移动 LCP ≤2.5s 由站长/独立验收在生产预发布环境执行并留档（本轮标 NOT TESTED，不宣称通过）。
4. **生产 `jobs.mode` 保持 `off`**：M4 候选发布不启用 live 招聘索引/调度；`/jobs/remote-rn/` 继续保持 `noindex,follow` 且不入 sitemap；`$19` 不开放；`$39` 商品与支付配置不变。
5. **上线前恢复点**：站长记录当前生产 deployment `b8c4c75b-41ab-48b8-9208-bfad6690a693` 并确认控制台可回滚；按 `M4-Rollback.md` 执行一次回滚确认。
6. **独立验收对 P2 的处置**：焦点环深色对比度等 P2 可作为后续优化，但如验收人按 WCAG 判定必须修复，则修后重建并复测 A18/溢出矩阵。

## 不授权/本轮未做

- 未推送 `feature/v2-release-candidate`、未合并 main、未部署生产、未触发 GitHub Actions 生产部署、未改生产支付/邮件、未开启生产招聘调度、未开放 `$19`、未改历史/DNS、未删除原始证据。

## 建议给站长的一句话

候选包可提交独立验收；若独立验收确认 P0=0 且条件 1–5 完成，则建议按发布步骤在维护窗口部署默认 off 构建（不启用招聘 live），否则维持现状。
