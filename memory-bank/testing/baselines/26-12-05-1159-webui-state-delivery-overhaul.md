# 7392 passed + 9 skipped + 1 xfailed —— S4a 字段级协议核心落地后基线

> 摘要: S4a 字段级协议核心落地后基线（含评审四轮修复：11 降级源假注入、镜子不测 JS 字段消费、unrecognized 接缝假绿、G1 无守阵、删除留痕冲突）
> 基线时间: 2026-12-05 11:59

## 验收数字

```
TOTAL                                                32059  32059     0%
7392 passed, 9 skipped, 1 xfailed, 14 warnings in 301.78s (0:05:01)
```

相对上一条切片（7386 passed / 9 skipped）：passed +6、xfailed +1（S4a 字段级协议核心 + 11 降级源双守阵 + JS 字段消费探针 + G1 夹具守阵新增用例；unrecognized 前端消费接缝按 D22 推迟 S6/S7，以 xfail 留痕）。测在评审四轮收敛、修复全部落地的树上。Linux 侧未重测。

**Refs:** memory-bank/tasks/26-12-05-0050-webui-state-delivery-overhaul.yaml

## 本改动面

- `src/auto_qb/webui/runtime_views.py`：`_merge_rows` 逐字段做差并回报字段名集，时间线条目记字段名（值回放时现取，R1），归约按代顺序回放取净效应（D20）；`full` 标志恒在，11 个 full 降级理由（D19）只触全量重建、不产生 full 代；组行 members 仍逐代由 B3 反查重物化机制刷新。
- `src/auto_qb/webui/runtime.py`、`runtime_stream.py`、`server/routes/state.py`：协商参数 `delta=1` 退役（D17）、历史全量形状守阵删除；422 参数校验与 full 兜底保留。
- 追剧页（D22）未识别列表整份随增量带上；前端 polling.js 消费推迟 S6/S7，以 xfail + skip 守阵如实留痕（不假装 show 增量已完整）。
- 守阵：`tests/unit/test_webui_delta_delta.py`（11 登记点静态+行为双守阵、删除清单留痕）、`test_webui_delta_mirror.py`（真实字段级载荷喂 JS 探针逐轮比全量行、fuzz/perf 打标、头部口径同步）、`test_state_delivery_fixture.py`（G1 夹具守阵，实测 3.46/1.44 KB、5.79/2.41 KB 达标）。
- 评审：分面（正确性 + 安全 + 测试缺口）四轮收敛至零 actionable，计数取 `review.findings.counts`（全轮累计口径见本批提交信息的 `Review:` trailer）。四类 major 变异验证（改名登记点、JS 丢字段补丁、JS 消费 unrecognized、整行重发）均转红后还原；末两轮为清单漂移修复（补 2 登记 / 删 1 幽灵 / 恢复删除留痕）。
