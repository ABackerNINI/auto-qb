# 7111 passed + 6 skipped —— RM04-39 真机用例与原生改目录快照滞后幂等修复

> 摘要: 未开始种子原生改目录补齐 P4 真机用例；耐久轮暴露产品 store 快照滞后导致的重复 setLocation，已以 qB 现场双读幂等门修复。
> 基线时间: 2026-12-01 07:29

## 验收数字

- `TOTAL                                                31820  31820     0%` —— src 覆盖率总量行(Windows 本机实测；coverage-xdist-zero 形态同前；缺口净额 = 31820 − 31803 = **+17**，分母随新增 1 条单测守阵扩张)
- 汇总行: `7111 passed, 6 skipped in 289.48s (0:04:49)` —— `test.full` 实测誊写，退出码 0 全绿
- 环境: Windows 本机(非 Linux Docker testbed)；`[ok] test.full (291.0s)`，经项目 task id 运行
- 平台口径: 上片 `26-12-01-0515` 亦为 Windows 本机；Linux 侧本轮未重测，不混采
- 真机: `real.up -- --port all` → `[ok] 56589/56590 启动成功`；`real.guard` 双实例真实种子 0、自造 0；`real.run -- --case RM04-39 --yes` 修复后连续两遍 `[ok] real.run` + `1 passed in 6.00s` / `1 passed in 7.29s`；收尾 `real.guard` 双净 + `real.down` 双实例优雅退出
- 耐久断轮: 修复前第二遍 `1 failed in 7.03s`，根因 = 产品 store 快照仍留 src 而 qB 现场已到 dst，复投重复下发原生 setLocation；属产品幂等缺口，非环境假红

## 本改动面

- `src/auto_qb/core/modules/relocate_exec.py`: `_native_move_item` 增 `_live_at_dst` 现场双读幂等门(qB `torrents_info` 现取 save_path)；产品快照与 qB 现场任一已在 dst 即 skip，现场读失败保守回落原判定，不把读失败伪装成功
- `tests/unit/test_relocate_never_started.py`: 新增 `test_never_started_native_move_idempotent_when_store_stale`，以快照滞后副本钉死 RM04-39 耐久轮缺口，断言复投 skip 且零重复 setLocation；测试计划清单同步
- `tests/real/rm04_relocate/test_rm04_never_started_native_move.py`: 新增 `[RM04-39]` L3 真机用例。A 正向腿验证 progress=0 + 声明文件/孪生全 miss + `.fastresume` 已在场仍即时原生改目录、零 job/零闸门/零延后/dst 无数据；A3 腿验证幂等复投；B 负向腿验证完成但声明文件被删仍 `GATE_SOURCE_MISSING` 硬拦
- `memory-bank/testing/real-baselines/26-12-01-0729-real-rm04-never-started-native-move.md`: 本轮真机三态与证据落点
- 真机用例不进 `tests/` 全量基线，故覆盖率分母净额只计新增单测；真机 PASS 单独记入 real-baselines
