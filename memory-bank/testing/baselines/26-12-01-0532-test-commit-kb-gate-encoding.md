# 7098 passed + 7 skipped(根) —— 修 KB 闸门复跑探针裸跑乱码假红

> 摘要: 修 KB 闸门复跑探针裸跑乱码假红
> 基线时间: 2026-12-01 05:32

## 验收数字

- `TOTAL                                                31666  31666     0%` —— src 覆盖率总量行(Windows 本机实测,
  coverage-xdist-zero 形态同前; 缺口净额 = 31666 − 31666 = **0**)
- 汇总行: `7098 passed, 7 skipped in 348.36s (0:05:48)` —— `test.full` 实测誊写, 退出码 0 全绿
- 环境: Windows 本机(非 Linux Docker testbed); `[ok] test.full (350.2s)`, 经项目 task id 运行
- 平台口径: 上片 26-12-01-0056 亦为 Windows 本机; Linux 侧本轮未重测, 不混采
- 定向红验: 裸 `uv run pytest ... -k test_post_rebase_rerun_scans_remote_merged_kb` 修复前 10/10 恒红
  (中文判红证据经 UTF-8 解码变 U+FFFD), 修复后裸跑与 `commands run test.one` 双绿;
  `test.pkg` 764 passed + 78 subtests passed

## 本改动面

- 根因: 闸门探针按系统码页输出中文 `日期在未来`, `_pipeline.run_capture` 固定按 UTF-8 + replace 解码;
  `commands run` 环境注入 UTF-8 时绿, 裸 pytest/CI 无该注入时判红证据变乱码, 断言假红
- 修法: `.commands/my-commit-flow/scripts/test_commit.py` 探针判红标记改 ASCII `FUTURE_DATE`, 断言同步;
  闸门 UTF-8 解码契约与生产代码零改动
- 坑档: `memory-bank/pitfalls/ops/console-encoding.md` 新增「测试探针变体」节, 复发 +1 并写没命中原因
- 评审: 首轮 1 子代理零发现(检 0/0, 轮 1), `ship.gate` 全绿; 未提交/未推送(用户未授权)
