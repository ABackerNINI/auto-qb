# 7367 passed + 9 skipped —— S1 排空幂等门与回放守阵落地后基线

> 摘要: S1 排空幂等门与回放守阵落地后基线（含评审修复：三桶回放守阵 + 同字段连拍换代用例）
> 基线时间: 2026-12-05 08:48

## 验收数字

```
TOTAL                                                31977  31977     0%
7367 passed, 9 skipped, 14 warnings in 304.51s (0:05:04)
```

相对上一条切片（7365 passed / 9 skipped）：passed +2、skipped 不变（S1 新增两个守阵用例：排空回放三桶、同字段连续两拍换代）。测在评审两轮收敛、修复全部落地的树上。Linux 侧未重测。

**Refs:** memory-bank/tasks/26-12-05-0050-webui-state-delivery-overhaul.yaml

## 本改动面

- `src/auto_qb/webui/runtime.py`：新增 `_drained_snapshot` 记录上次排空读到的 S1「最近一轮」快照（last_added / last_removed / delta_fields 三元组）。
- `src/auto_qb/webui/runtime_views.py`：`_drain_delta_locked` 在 `group_key_migrations` 消费之后加对象身份门——三个快照对象身份全同上次即跳过键集推导，避免任务线无新应用轮时把上一轮未变化行重发；门只加在快照推导段，迁移待办消费不受约束。
- `tests/unit/test_webui_delta_mirror.py`：新增排空回放守阵（5 轮生产节拍，torrent/group/show 三桶逐轮断言未变化行重发为零、任务线 flush 后三桶 pending 全空）与同 hash 同字段连续两拍换代用例（钉死身份判据不能用内容相等替代）。两例均做过变异验证（关门 / `is` 改 `==` 转红，恢复转绿）。
- 既有守阵回归：门控跳拍键集不丢、纯重键轮当拍 full 重建均仍绿。
- 评审：分面（正确性 + 测试缺口）两轮收敛至零 actionable，计数取 `review.findings.counts`（全轮累计口径见本批提交信息的 `Review:` trailer）。
