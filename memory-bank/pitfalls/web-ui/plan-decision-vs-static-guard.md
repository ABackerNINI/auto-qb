# 计划拍板方案与现行静态守阵冲突

> 摘要: 计划/拍板阶段定的方案可能与现行静态守阵冲突——拍板前不读守阵，落地即判红；实证：计划 D10 拍板「`_finishToast` 原位改文案」与 `webui_static_scan_js.py:608-660` 强制的两段式（`_runningToast` 建 / `_settleRunningToast` 结算）冲突，用户 2026-11-28 拍板更正为两段式后计划与实现同改口径。
> 触发: 拍板方案, 静态守阵, 原位改文案, 两段式, 计划改版, 守阵判红, busy toast
**Refs:** memory-bank/tasks/26-11-28-0741-webui-open-path-hang.md

## 本篇只回答

计划/拍板阶段定的方案在落地时与现行静态守阵冲突，如何发现、如何按用户拍板更正而不绕过守阵。

### 拍板「原位改文案」撞上现行「两段式」静态守阵

- **触发**: 写计划 / grilling 拍板时按记忆或旧惯例定方案（如「终态 `_finishToast` 原位改文案」），未先读现行静态守阵（`tests/unit/webui_static_scan_js.py:608-660` 早已强制「进行中→结果两段式」：sticky 只能由 `_runningToast` 建、结算必须走 `_settleRunningToast`、全栈调用点下限 10），方案落地即被守阵判红。
- **判别**: 守阵报「进行中条的结算没有走 `_settleRunningToast`（定义缺失或全量调用点仅 N 处，下限 10）」或「有 sticky 提示条绕开了统一工厂 `_runningToast`」；用户侧症状是回执快时「第一个窗口被第二个顶掉」（原位改字让进行中条只活几百毫秒）。
- **处置**: ①拍板前 grep 相关静态守阵（`webui_static_scan_js.py` 等）确认现行口径，别凭记忆写方案；②冲突时**不绕过守阵**，请用户拍板更正方案（本案：D10 改采两段式），计划 §03/§06 与前端实现同改口径，旧方案标注废弃；③计划改版走 `kb.bump` 追加 R 行 + 抬 `doc-updated`（同文件内改版，不堆 `-v2` 新文件）；④记坑档 + `kb.index` 重建索引。
- **守阵**: `tests/unit/webui_static_scan_js.py:608-660`（sticky 供给面唯一、归档文案不得写进行时态、`_settleRunningToast` 调用点下限 10）；`tests/unit/test_webui_open_path_three_state.py`（两段式三态 + 按目标幂等）。
- **复发**: 0
