# 7073 passed + 6 skipped —— cap 债务清理后全量守阵

> 摘要: cap 债务清理后全量守阵
> 基线时间: 2026-11-28 07:45

## 验收数字

`commands run test.full` 实测: `7073 passed, 6 skipped, 1 warning in 168.09s (0:02:48)`; TOTAL `31453 / 31453 / 0%` —— 本机 `pytest tests` 覆盖率恒 0% 是已知环境口径, 非回归, 见 [pitfalls/testing/coverage-xdist-zero.md](../../pitfalls/testing/coverage-xdist-zero.md)。与上一条基线 26-11-28-0402 的 `7073 passed / 6 skipped` 逐位持平(纯文档轮, 零产品代码与测试改动)。

## 本改动面

- 清 cap 债务四件(整段原样外迁到 `attachments/`, 原位留指针): `pitfalls/ops/console-encoding.md`(CLI gtm 段 1,186 字符) / `pitfalls/testing/tmpdir.md`(基线临时目录与覆盖率落点段 535 字符) / `tasks/26-11-22-0603-backend-relocate-foreign-gate.md`(进度日志 R0/R2/R3 共 5,685 字符) / `tasks/26-11-27-0548-webui-sse.md`(进度日志 R0/R1 共 1,283 字符)。
- 新增四份附件: `pitfalls/ops/attachments/console-encoding-cli-gtm.md` / `pitfalls/testing/attachments/tmpdir-baseline-coverage.md` / `tasks/attachments/26-11-22-1617-backend-relocate-foreign-gate-progress-archive.md` / `tasks/attachments/26-11-27-1617-webui-sse-progress-archive.md` —— 逐行守恒核对缺失 0 行, 未压文案。
- 新坑档 `pitfalls/kb/cap-externalize-empty-heading.md`: 坑档条目外迁后留空 `###` 标题会被三字段守阵判红(首轮 test.full 红, 修后全绿)。
- 机检: `doc.caps -- --strict` / `kb.check` / `doc.links` / `doc.drift` 全绿。
