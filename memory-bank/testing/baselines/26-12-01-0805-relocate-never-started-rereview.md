# 7120 passed + 7 skipped —— RM04-39 评审修复: accepted-after-job / 延后现场幂等 / 9 条守阵补齐

> 摘要: 首轮可评审 findings 10 条（major 1 / minor 8 / nit 1）全部当场修；accepted 回执改到建账成功后发出，延后清单补齐 qB 现场双读幂等门，9 条测试缺口补齐。
> 基线时间: 2026-12-01 08:05

## 验收数字

- `TOTAL                                                31827  31827     0%` —— src 覆盖率总量行(Windows 本机实测；coverage-xdist-zero 形态同前；缺口净额 = 31827 − 31820 = **+7**，分母随 9 条新增单测扩张)
- 汇总行: `7120 passed, 7 skipped in 119.66s (0:01:59)` —— `test.full` 实测誊写，退出码 0 全绿
- 环境: Windows 本机；`[ok] test.full (120.7s)`，经项目 task id 运行；真机实例已 `real.down` 归位，未混采真机数字
- 平台口径: 上片 `26-12-01-0729` 亦为 Windows 本机；Linux 侧本轮未重测，不混采
- skipped 由上片 6 变 7，本批改动未触及跳过判据；按实测如实保留，不手工贴合

## 本改动面

- `src/auto_qb/core/modules/relocate_exec.py`:
  - 评审 F1(major): `accepted` item 从「拆桶即发」改为「`_start_job` 成功建账后才发」；下游部署闸/组闸/confirm/探测闸拦截或建账失败时不再给空头「已受理」承诺，保持 accepted 在前、started 在后的回执顺序
  - 评审 F2(minor): `_flush_deferred` 对齐即时路径，以 `_live_at_dst` 做 qB 现场 save_path 第二道幂等门；读失败/读不全保守回落 store 快照，不猜到位
  - 评审 F3(nit): `_native_move_item` docstring 改为「零写 API」，明确 dry-run 仍可能发生只读现场查询
- `tests/unit/test_relocate_never_started.py`: 新增 9 条守阵 —— 下游闸门不发 accepted、dry-run 零写、setLocation 失败可重试、现场读四类不可信回落、延后现场幂等、延后失败留账再补发、已报 hash 去重、任务线钩子、多成员延后清单/汇总/逐个补发；测试计划清单同步
- 真机用例 `tests/real/rm04_relocate/test_rm04_never_started_native_move.py` 本轮未改，仍保持修复后连续两遍 PASS
- 本批为评审修复轮，记账/生成物(基线切片)不计行、不入可评面
