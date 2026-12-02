# 7148 passed + 8 skipped —— 整组移动探测自动完成与失败分流改造

> 摘要: 整组移动探测自动完成与失败分流改造
> 基线时间: 2026-12-02 05:54
**Refs:** memory-bank/plans/26-12-02-0054-plan-relocate-confirm-probe-reask-three-step.html, memory-bank/tasks/26-12-02-0114-webui-relocate-probe-autocomplete.md, memory-bank/issues/26-11-24-2150-bug-relocate-probe-reask-ui-loop.html

## 验收数字

- `TOTAL                                                31914  31914     0%` —— src 覆盖率总量行(本切片实测)
- 汇总行: `7148 passed, 8 skipped in 290.47s (0:04:50)` —— 提交前收尾 `test.full`
- 环境: Windows 本机；`test.full` 经项目 task id 运行，未手工设置 `TMPDIR`
- 定向复核: 后端 33 条（含摘要一致 / 不一致 / 缺摘要 / 多组 fail-closed），前端 73 条（含 cmd_id 晚到一次性分派、spinner/busy 禁用、两层失败窗），均由主会话独立复跑全绿
- 真机 S6（新真机切片替代 S4④ 旧判据）本轮未执行，见任务档案/issue 的 BLOCKED 留痕；本切片数字只覆盖自动化面

## 本改动面

- `src/auto_qb/core/modules/relocate_mod.py`: pending 新增可选 `confirm_evidence` 轻量摘要（写入/深拷/合并保真），docstring 口径改为「轻量确认摘要、不存完整 verdict 快照」
- `src/auto_qb/core/modules/relocate_exec.py`: `probe_confirm_evidence` 单一构造函数 + `_replay_confirm_evidence` 重算比对；一致继承 confirm 自动完成，缺摘要/不一致/多组拆组退 confirm 闸；探测中回执文案按实际分支校正
- `src/auto_qb/webui/static/shared/drawer.js` / `commands.js` / `tpl/popovers.html`: probing 哨兵、探测中模态（环形 spinner + 禁用确认钮 + 保留取消）、按 cmd_id 晚到终态一次性分派、两层失败窗（env 分类 + 现在能否搬三路径）
- 测试: `test_relocate_probe_gate_async.py` / `test_relocate_probe_consume.py` / `test_web_relocate.py` / `test_webui_static_r4_drawer.py` / `test_webui_static_dom_panel_dialogs.py` 改判与补例，头部「测试计划」清单同步
