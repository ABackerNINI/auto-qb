# 7123 passed + 7 skipped —— 新锚点 r1 修复: 多成员延后补发明细逐成员单 hash

> 摘要: 远端独立提交 `6f2c4569` 带 `Review:` trailer 使机械锚点前移，本批按新锚点重新评审。r1 两条过检 minor 当场修：`_flush_deferred` 的 started 补发明细从「每条包全组 hash」改为「每条只含自身 hash」；多成员守阵从集合断言改为逐条精确断言。
> 基线时间: 2026-12-01 08:41

## 验收数字

- `TOTAL                                                31874  31874     0%` —— src 覆盖率总量行(Windows 本机实测；与上片持平，本轮只改明细形态与断言，不增测试函数)
- 汇总行: `7123 passed, 7 skipped in 99.20s (0:01:39)` —— `test.full` 实测誊写，退出码 0 全绿
- 环境: Windows 本机；`[ok] test.full (100.0s)`，经项目 task id 运行；真机实例仍处 `real.down` 归位态
- 平台口径: 上片 `26-12-01-0834` 亦为 Windows 本机；Linux 侧本轮未重测，不混采
- skipped 与上片 7 持平，按实测如实保留

## 本改动面

- `src/auto_qb/core/modules/relocate_exec.py`:
  - 新锚点评审 F1(minor): `_flush_deferred` 补发明细 `"hashes": [e["hash"]]` 取代嵌套全组推导，避免两条 item 各带两枚 hash 导致 `truth.results` 成员重复
- `tests/unit/test_relocate_never_started.py`:
  - 新锚点评审 F2(minor): 多成员延后补发改为 `[["HB"], ["HC"]]` 逐条精确断言 + 每条 len==1，替代原跨 item 集合断言
- 远端锚点提交 `6f2c4569` 是独立的 `ship.commit` 推送结果行修复，与本批 relocate 改动无交叉；sync 已快进且本地未提交改动原样保留
- 真机用例本轮未改，仍保持修复后连续两遍 PASS
- 本批为评审修复轮，记账/生成物(基线切片)不计行、不入可评面
