# 7207 passed + 8 skipped(根) —— kb.nav 台账戳保留到分回归修复

> 摘要: 修复 gen_doc_map._date_stamp 的旧展示截戳口径 —— 该口径把 plans/reports 的 doc-added 从 HHMM 截成 YY-MM-DD, 导致 26-12-03 时间戳统一到分后 kb.nav 仍有 399 件(313 计划 + 86 报告)只显示到日期; 删除截断后原样透传, 新增两层守阵钉住精度。
> 基线时间: 2026-12-03 12:55
**Refs:** memory-bank/tasks/26-12-03-0451-memory-bank-timestamp-minute-unify.yaml

## 验收数字

- `TOTAL                                                31919  31919     0%` —— src 覆盖率总量行(本切片实测)
- 汇总行: `7207 passed, 8 skipped in 267.58s (0:04:27)`
- 包内脚本测试: `commands run test.pkg` 764 passed + 78 subtests passed(改了 `.agents/skills/memory-bank/scripts/` 脚本, 记为包内同口径复验)
- 环境: Windows 本机；`test.full` 经项目 task id 运行，reason 为 "kb.nav 台账戳保留到分回归修复"；默认并行 `-n 8`
- 机检电池: `kb.check` / `kb.docmap` 全绿；评审零发现(检 0/0 · 轮 1 · 基 e01fbd17d1c8)；债务如实保留(切片数 126≥120 告警、cap 债务 1 项)，本会话不清理

## 本改动面

- `.agents/skills/memory-bank/scripts/gen_doc_map.py`: 删除 `_date_stamp()`(旧 2026-09-28 展示口径, 把 `NN-NN-NN-NNNN` 截为前 8 位)；`collect()` 中 plans/reports 的 stamp 直接取 `doc-added` meta 原值, 缺失回落 `_stamp_of(path.name)`，并留 why 注释
- `tests/unit/test_kb_nav_data.py`: 新增 `test_nav_stamp_keeps_minute_precision`, 在 `gen_doc_map.collect()` 与 `nav_data.collect_nav()` 两层同时钉住到分(防只改一层的假绿)；头部测试计划清单同步
- `memory-bank/tasks/26-12-03-0451-...yaml`: `kb.wrap` 追加修复事件(checksum 机器同落)
- 实时导航数据复扫: 1576 件台账戳全部 HHMM, date-only 从 399(313 计划 + 86 报告)降至 0
