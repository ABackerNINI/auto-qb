# 7123 passed + 7 skipped —— r3 复评修复: 合并按 hash 粒度保留 pending 兄弟 / 进度解析单点

> 摘要: r3 四条过检发现全部当场修。同 cmd_id 增量合并改为按 hash 粒度摘除，部分成功时未成功的兄弟成员仍以 accepted 留在回执（计数文案同步）；补齐部分成功、merge 标记真路径、progress 不可判定表三类守阵；`GroupFacts` 同型 `float(... or 0.0)` 收编到 `_progress_of` 单点，坏值不再抛异常。
> 基线时间: 2026-12-01 08:34

## 验收数字

- `TOTAL                                                31874  31874     0%` —— src 覆盖率总量行(Windows 本机实测；coverage-xdist-zero 形态同前；缺口净额 = 31874 − 31855 = **+19**)
- 汇总行: `7123 passed, 7 skipped in 105.79s (0:01:45)` —— `test.full` 实测誊写，退出码 0 全绿
- 环境: Windows 本机；`[ok] test.full (106.8s)`，经项目 task id 运行；真机实例仍处 `real.down` 归位态
- 平台口径: 上片 `26-12-01-0825` 亦为 Windows 本机；Linux 侧本轮未重测，不混采
- skipped 与上片 7 持平，按实测如实保留

## 本改动面

- `src/auto_qb/webui/runtime_commands.py`:
  - 评审 r3 F13(minor): `_merge_relocate_receipt_items` 不再按整条明细 hash 集合交集整条丢弃；按 hash 粒度剔除已补发成员，剩余 pending 兄弟以同 cls 明细保留，accepted 的「N 个」文案同步重建
- `src/auto_qb/core/modules/relocate_plan.py`:
  - 评审 r3 F16(nit) 连带发现: 新增 `_progress_of` 保守解析单点（None/空串/坏值 → None），`_never_started_hashes` 与 `GroupFacts.progresses` 共用；后者坏值不再抛 `ValueError`，`GATE_INCOMPLETE` 按既有 `p is not None` 口径跳过不可判定成员
- `src/auto_qb/core/modules/relocate_mod.py` / `relocate_exec.py`: 沿用 r2 `merge=True` 增量合并标记（r3 F15 守阵钉住真路径必带、T4 默认不带）
- `tests/unit/test_web_relocate.py`: 新增多 hash accepted 部分成功守阵、T4 默认出站面不带 merge 对照；测试计划清单同步
- `tests/unit/test_relocate_never_started.py`: 进度不可判定扩成 None/空串/坏值/缺失表驱动；延后补发真路径断言 merge 标记；测试计划清单同步
- 真机用例本轮未改，仍保持修复后连续两遍 PASS
- 本批为评审修复轮，记账/生成物(基线切片)不计行、不入可评面
