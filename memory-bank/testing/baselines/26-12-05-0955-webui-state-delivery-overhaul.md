# 7382 passed + 9 skipped —— S2 组短号身份切换落地后基线

> 摘要: S2 组短号身份切换落地后基线（含评审三轮修复：索引 DoS/陈旧、格式边界、迁移 max 守阵）
> 基线时间: 2026-12-05 09:55

## 验收数字

```
TOTAL                                                32012  32012     0%
7382 passed, 9 skipped, 14 warnings in 278.99s (0:04:38)
```

相对上一条切片（7367 passed / 9 skipped）：passed +15、skipped 不变（新增组短号边界守阵、迁移与 max 合并用例，既有测试随短号口径改写）。测在评审三轮收敛、修复全部落地的树上。Linux 侧未重测。

**Refs:** memory-bank/tasks/26-12-05-0050-webui-state-delivery-overhaul.yaml

## 本改动面

- 组身份从 base64 长串切换为 32 位 blake2b-128 小写 hex 短号：指纹输入定版为组键元组的规范 JSON 文本；`encode_group_key` 删除，`decode_group_key` 仅留作 state 键面迁移。
- 组行 `key` 与 `removed.groups` 换短号；五处 HTTP 入口（组命令、流量路由、SSE `scope=group`、批量 keys、打开目录）统一经 `common.py:group_key_param` + 发布反查索引解析；格式错 400、查不到 404；打开目录仍只从索引取键、拒任意路径。
- `transitional_missing_skips` 键面换短号并做加载时一次性迁移（二次加载幂等、不丢计数、两旧键撞同短号取较大计数）。
- h11 1 MiB 覆盖撤销、恢复默认 16 KB；交互约定文档同步回写。
- 评审 major 修复：短号反查索引改为随发布代构建，miss 直接 404 不重建、不遍历 `store.groups`、不持 `view_lock`（32 次 miss + 128 keys 零重建计数守阵）；命中后 O(1) 核对当前组态，杜绝重键后旧短号解析旧元组。
- 定向 e2e 1 例（prism CTX-reopen）失败经独立核实为存量计时器竞速 flaky（已登记 flaky-ledger），被测菜单代码零改动、不触组路由，与本改无关。
- 评审：分面（正确性 + 安全 + 测试缺口）三轮收敛至零 actionable，计数取 `review.findings.counts`（全轮累计口径见本批提交信息的 `Review:` trailer）。
