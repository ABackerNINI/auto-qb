# 7397 passed + 9 skipped + 1 xfailed —— S4b singles hash 引用落地后基线

> 摘要: S4b singles hash 引用落地后基线（含评审两轮修复：镜子重物化分叉、auth 登录物化无守阵、delete_flow 消费位、体积阈值）
> 基线时间: 2026-12-05 12:56

## 验收数字

```
TOTAL                                                32064  32064     0%
7397 passed, 9 skipped, 1 xfailed, 14 warnings in 346.28s (0:05:46)
```

相对上一条切片（7392 passed / 9 skipped / 1 xfailed）：passed +5（S4b singles hash 边界 + 七消费位守阵 + 登录/删除链 node 电池 + 体积守阵新增用例）。测在评审两轮收敛、修复全部落地的树上。Linux 侧未重测。

**Refs:** memory-bank/tasks/26-12-05-0050-webui-state-delivery-overhaul.yaml

## 本改动面

- `src/auto_qb/webui/runtime_views.py`：全量拍 `singles` 与增量 `delta.singles` 在边界降为 hash 数组、`removed.singles` 口径对齐（D10）；内部完整行视图、行索引、逐字段差分未动——只改载荷形状，不改计算。前后端同一提交（D23 例外，singles 形状无兼容可做）。
- 前端七消费位逐点改写（auth.js 登录快照物化、add_torrent.js 搜索兜底、commands_optimistic.js 真值回查、decorate.js 总数与索引、delete_flow.js 删除查找、dialogs.js 分类计数、polling.js 合并/成员/物化）：未归组种子经 `memberByHash` 从 torrents 物化成独立拷贝，补丁到达时同步重物化（不变量 12）。
- 守阵：`test_webui_delta_mirror.py`（派生 singles 重物化条件对齐 JS、平铺专属字段补丁用例、singles 派生拷贝纳入 B≡A）、`test_webui_static_r4_poll_auth_lifecycle.py`（bootstrap 登录物化静态钉）、`test_webui_static_r4_node_batteries.py`（delete_flow node 电池，物化行 + `{hash}` 占位两例）、`test_state_delivery_fixture.py`（分组关闭库形全量拍体积守阵，实测 1574783→800801 B / gzip 342406→179873 B，比值 0.525，阈值收紧至 0.6 锚定 S0）。
- 评审：分面（正确性 + 安全 + 测试缺口）两轮收敛至零 actionable，计数取 `review.findings.counts`（全轮累计口径见本批提交信息的 `Review:` trailer）。四组变异验证（镜子条件回退、删 auth.js 物化行、删除链字符串消费、删 `x &&` 守卫）均转红后还原，src/ 零残留。
- 全量 e2e 4 failed：经独立核实为 S4a 协议切换后的存量用例（断言 `delta.groups` 携带完整 members，稀疏补丁已退役该形状），与本批无关；已在任务档留痕，B9 收口统一处置。
