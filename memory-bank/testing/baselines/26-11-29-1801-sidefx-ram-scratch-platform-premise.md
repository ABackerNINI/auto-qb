# 7077 passed + 23 skipped(Linux testbed) —— sidefx 内存盘放行断言平台前提修复

> 摘要: sidefx 内存盘放行断言平台前提修复(Z:/R 字面量 POSIX 失配红转绿)
> 基线时间: 2026-11-29 18:01

## 验收数字

- `TOTAL: 31666 statements, 31666 missed, 0%` —— src 覆盖率总量行(本切片实测; 与 coverage-xdist-zero 坑档所记
  `pytest tests` 收集面形态同签名)
- 汇总行: `7077 passed, 23 skipped, 1 warning in 91.05s (0:01:31)`
- 环境: Linux Docker testbed(`auto-qb-testbed` 常驻容器); `test.full` 经项目 task id 运行
- 定向复跑: `test.one -- tests/unit/test_sidefx.py tests/unit/test_tmp_bootstrap.py` 19 passed / 1 skipped
  (skip 为既有非 Windows AUMID 跳过); `test.one -- tests/unit/test_traffic_qb_bucket_cache_perf.py` 4 passed

## 本改动面

- `tests/unit/test_sidefx.py`: `test_sidefx_ram_scratch_allowed_and_outside` 放行半边收进 `if os.name == "nt":`
  前提块(盘符路径语义前提), 面外半边平台无关照跑; 守卫 `tests/unit/sidefx.py` 零改动
- 新坑档: `memory-bank/pitfalls/testing/sidefx-ram-scratch-platform-premise.md`
- Windows 侧行为逐字未变(放行半边在 nt 上仍是原三条断言), 由 Windows 侧同步后全量背书
