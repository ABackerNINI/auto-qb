# 7386 passed + 9 skipped —— S3 前端合并缝落地后基线

> 摘要: S3 前端合并缝落地后基线（含评审两轮修复：真值快照污染、镜子假绿、引用幂等）
> 基线时间: 2026-12-05 10:31

## 验收数字

```
TOTAL                                                32012  32012     0%
7386 passed, 9 skipped, 14 warnings in 274.29s (0:04:34)
```

相对上一条切片（7382 passed / 9 skipped）：passed +4（新增 S3 client seam node 电池与镜子用例）。测在评审两轮收敛、修复全部落地的树上。Linux 侧未重测。

**Refs:** memory-bank/tasks/26-12-05-0050-webui-state-delivery-overhaul.yaml

## 本改动面

- `src/auto_qb/webui/static/shared/polling.js`：`applyStateRows` 脏行由整行替换改为 `{...row,...up}` 叠加成新实例，未脏行引用原样保留（服务端仍整行协议时对今天输出逐项等价）；成员 upsert/removed 的 hash 集独立驱动组行 `members` 重物化（含「成员补丁不带组行补丁」），组行自身 upsert 也重物化；新组先浅拷贝再物化，避免污染真值快照；空 delta 桶不换数组引用。
- `src/auto_qb/webui/static/shared/commands_optimistic.js`：真值快照只取载荷行 `hasOwnProperty` 的补丁键，空集不立快照。
- `tests/unit/test_webui_delta_mirror.py`：Mirror 改叠加语义并缓存派生 members 状态，node 探针逐轮比较 JS 实际 `vm.groups[].members`，杜绝「Python 自算、前端漏物化仍恒绿」的假守阵。
- 新增 `tests/unit/test_webui_s3_client_seam.py`（node 电池，稀疏补丁注入、空补丁引用恒等、一 hash 多组、count 已知边界留痕），登记入 `_tmp_bootstrap.py`。
- 评审：分面（正确性 + 测试缺口）两轮收敛至零 actionable，计数取 `review.findings.counts`（全轮累计口径见本批提交信息的 `Review:` trailer）。五类变异验证（回退新组浅拷贝、摘 full 物化、摘 delta 重物化、空桶恒赋值、删 applyRows 早退）均转红后还原。
