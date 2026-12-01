# 7122 passed + 7 skipped —— r2 复评修复: progress 不可判定保守回落 / 延后回执增量合并

> 摘要: 复评 r2 两条过检 minor 全部当场修。`progress` 缺失/None/空串不再借默认 0.0 判未开始；延后成员两段回执新增 `merge=True` 增量合并标记，同 cmd_id 多组逐批补发不再互相覆盖，同时保留 T4 探测终态 last-write-wins 形态。
> 基线时间: 2026-12-01 08:25

## 验收数字

- `TOTAL                                                31855  31855     0%` —— src 覆盖率总量行(Windows 本机实测；coverage-xdist-zero 形态同前；缺口净额 = 31855 − 31827 = **+28**，分母随 2 条新增单测扩张)
- 汇总行: `7122 passed, 7 skipped in 110.55s (0:01:50)` —— `test.full` 实测誊写，退出码 0 全绿
- 环境: Windows 本机；`[ok] test.full (111.6s)`，经项目 task id 运行；真机实例仍处 `real.down` 归位态，未混采真机数字
- 平台口径: 上片 `26-12-01-0805` 亦为 Windows 本机；Linux 侧本轮未重测，不混采
- skipped 与上片 7 持平，本批改动未触及跳过判据；按实测如实保留

## 本改动面

- `src/auto_qb/core/modules/relocate_plan.py`:
  - 评审 r2 F11(minor): `_never_started_hashes` 去掉 `or 0.0` 默认值，`progress` 缺失/None/空串/不可解析一律 `continue`，不绕过 `never_started_of` 的保守门；E2.2「账面完成但数据被挪走」仍走 `GATE_SOURCE_MISSING`
- `src/auto_qb/core/modules/relocate_mod.py` / `relocate_exec.py` / `webui/runtime_commands.py`:
  - 评审 r2 F12(minor): `_probe_receipt_publish` 新增 `merge` 标记，仅 `merge=True` 时出站条目多带该键（默认形状不变，兼容性守阵）；`_flush_deferred` 补发改走增量合并；消费侧按 hash 让位旧明细，汇总其它组已落明细，保留 T4 探测终态 last-write-wins 既有语义
- `tests/unit/test_relocate_never_started.py`: 新增 `progress=None` 保守回落守阵；测试计划清单同步
- `tests/unit/test_web_relocate.py`: 新增同 cmd_id 多组延后补发合并守阵（accepted 由 started 按 hash 替换）；测试计划清单同步
- 真机用例 `tests/real/rm04_relocate/test_rm04_never_started_native_move.py` 本轮未改，仍保持修复后连续两遍 PASS
- 本批为评审修复轮，记账/生成物(基线切片)不计行、不入可评面
