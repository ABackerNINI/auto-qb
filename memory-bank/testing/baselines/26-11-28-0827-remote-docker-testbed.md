# 7073 passed, 6 skipped, 2 warnings in 467.62s (0:07:47) —— 客户机远程 docker 回落批(ensure_docker 单点)

> 摘要: 客户机远程 docker 回落: testbed 常规测试手段(26-11-28)
> 基线时间: 2026-11-28 08:27
**Refs:** memory-bank/tasks/26-11-28-1618-test-remote-docker-testbed.md

## 验收数字

TOTAL                                                31453  31453     0%
7073 passed, 6 skipped, 2 warnings in 467.62s (0:07:47)

`commands run test.full` 于 2026-11-28 在**客户机**(Windows VM, 无本地 docker 引擎)对 sync 后组合树实测: HEAD=`064a5700fc81e6ac083d0dd60620df0ff690fded`(= Gitee develop tip, 含当日远端 12 笔合并)。本轮全绿。

## 耗时环境注记

- 467.62s 为**客户机 VM 采样**(-n 8 同口径); 同日宿主机侧组合树切片(26-11-28-0241)为 165.95s —— 客户机侧全量约为宿主机 3 倍量级, 后续跨机对比耗时以此为准(均为单次采样, 区间口径见 baseline.md「耗时与覆盖率口径」)。
- 语句数 31453 与 26-11-28-0241 切片一致(passed 7071→7073 / skipped 7→6 差异来自该切片之后同日的守阵增量)。

## 包内脚本测试

- `commands run test.pkg` 于同日合并树实测: 582 passed, 51 subtests passed in 245.44s(客户机 VM); 其中含本批新增 test_linux_ci.py 守阵 12 条(ensure_docker 回落面 + 探针契约 + 端口解析)。
