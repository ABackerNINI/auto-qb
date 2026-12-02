# 7178 passed + 8 skipped —— 整组移动探测自动完成与失败分流改造（评审修复后终版）

> 摘要: 整组移动探测自动完成与失败分流改造（评审修复后终版）
> 基线时间: 2026-12-02 06:28
**Refs:** memory-bank/plans/26-12-02-0054-plan-relocate-confirm-probe-reask-three-step.html, memory-bank/tasks/26-12-02-0114-webui-relocate-probe-autocomplete.md, memory-bank/issues/26-11-24-2150-bug-relocate-probe-reask-ui-loop.html

## 验收数字

- `TOTAL                                                31914  31914     0%` —— src 覆盖率总量行(本切片实测)
- 汇总行: `7178 passed, 8 skipped in 299.89s (0:04:59)` —— 评审修复后 `test.full`
- 环境: Windows 本机；`test.full` 经项目 task id 运行，未手工设置 `TMPDIR`
- 与修复前切片的关系: `26-12-02-0554` 片记 7148 passed（实施后、评审前）；本片为 F1（晚到 confirm 桶 UI 收口）与 F2-F4（三处测试缺口）修复后的终版，两条各自是不可变快照，当前事实源为本片
- 定向复核: 后端 48 条（含新增 3 条构造函数/深拷/合并语义用例）、前端 51 条（含新增 4 条晚到 confirm 重发回路），均由主会话独立复跑全绿
- 真机 S6（新真机切片替代 S4④ 旧判据）本轮未执行，见任务档案/issue 的 BLOCKED 留痕；本切片数字只覆盖自动化面

## 本改动面

- 评审 F1（`drawer.js`）：`_relocateProbeTerminal` 成功分支先读 `truth.summary.confirm`，>0 走 `_relocateProbeConfirm` 复用确认框 + `repost(true)` 带 confirm 重发，不谎报成功；探测受理锁存 post 闭包供晚到回执重发，闭包丢失时用回执 hashes/target 兜底 bulk 重发
- 评审 F2/F3/F4（测试）：`test_relocate_probe_async.py` 补 `confirm_evidence` 合并覆盖/保留与 `_probe_pending_copy` 深拷用例；`test_relocate_probe_consume.py` 补 `probe_confirm_evidence` 纯函数边界用例（gate 去重、空白 hash、facts=None、非 dict verdict）
- 本批改判留痕只在计划 §06 与新切片；D6/D8 原计划件、`26-11-22-0905` 与 S4④ 旧判据切片冻结不改
