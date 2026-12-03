# 7225 passed + 7 skipped —— P1 收尾全量复核

> 摘要: P1 收尾全量复核
> 基线时间: 2026-12-03 16:44

**Refs:** memory-bank/plans/26-12-03-1310-plan-pitfall-remediation.html

## 验收数字

`commands run test.full -- --reason "P1 收尾全量复核"` 实测输出(TOTAL 行按原样誊写, 不做覆盖率推断):

```
  TOTAL                                                31919  31919     0%
  7225 passed, 7 skipped in 282.53s (0:04:42)
```

- 汇总行: **7225 passed + 7 skipped(Windows)**；全量绿。
- 相对上一基线的新增来自 P1 四项机械守阵与其守阵用例；本片只记实测数字，口径见 `testing/baseline.md`。

## 本改动面

- S1 contract-api: 新增 `tests/unit/test_webui_contract_parity.py`（VIEW_ARRAYS 参数化契约比对 + 静态禁裸读），修正三处陈旧注释与一处残留注释。
- S2 log-capture: `tests/unit/` 全树 `caplog` 迁至 `capture_logs`；`tests/unit/conftest.py` 加 collection 机械禁令（单白名单）；`test_logging.py` 补 INFO 守阵。
- S3 flaky-midnight: `test_flaky_timing_guards.py` 加第 6 个 AST 扫描器与红验探针；`flaky_allowlist.py` 加三张豁免表；`test_web_longtail_traffic.py` 补一处尾桶钉钟。
- S4 extension-bridge: 扩展侧新增 `guardedSiteFetch` 单一站点取数出口、`shared-core.js` 共享纯函数，静态禁绕过与 ledger→badge 顺序守阵入 `test_extension_proxy_*`。
- 收尾: 四份坑档的可根治子项外迁 attachments 留指针；生产 logging 与 MV3 权限两点保留为未闭环。
- 未动: `config.yml`、`auto-qb-data/`、生产 Python 业务代码。
