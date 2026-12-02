# 7086 passed + 6 skipped —— WEBUI 打开目标文件夹偶发卡死：未确证加固（S0-S2 收口）

> 摘要: WEBUI 打开目标文件夹偶发卡死：未确证加固（S0-S2 收口）
> 基线时间: 2026-11-28 20:06
**Refs:** memory-bank/tasks/26-11-28-0741-webui-open-path-hang.md

## 验收数字

`commands run test.full` [ok] 463.5s = **7086 passed, 6 skipped, 1 warning in 461.57s (0:07:41)**; TOTAL 表 31666 / 31666 / 0%。
前端 e2e `open-path-three-state` 4 passed（prism/atlas 双皮肤桩真跑，非标注未跑）；`test.one test_webui_open_path_three_state` 2 passed + 静态守阵 12 passed。真机 CDP 按 o 20 次 + 右键 20 次未实跑（环境缺 qB/前台条件），不记通过。

## 本改动面

五批提交：
- `3a9815c5` S0 取证埋点：`cli.py` / `infra/utils.py` / `routes/fs.py` + `tests/unit/test_web_open_path_hang_s0.py`。
- `f56046f5` 看门狗覆盖运行期并防启动看门狗误 cancel：`cli.py` / `routes/fs.py` / 同测试文件。
- `3a28c256` S1.1 批次1：`infra/open_path_diag.py`（新）/ `infra/utils.py` / `cli.py` + `tests/unit/test_utils_open_path_isolated.py`（新）。
- `07263f57` S1.1 批次2：`infra/file_access.py` / `webui/commands.py` / `commands_common.py` / `runtime.py` / `runtime_commands.py` / `routes/fs.py` + 守阵口径同步（`test_web_hr_fs.py` 等）。
- `446370d7` S1.2 前端：`static/shared/menu.js`（两段式 `_runningToast` / `_settleRunningToast` + 按目标 inflight 闸 + 复制路径兜底）+ `tests/e2e/open-path-three-state.spec.mjs`（新）+ `tests/unit/test_webui_open_path_three_state.py`（新）。

口径：按 D7/S1' 走未确证加固分支——根因未确证，属加固非修复，不写已修复；S0.3 未复现（qB 离线/无前台条件），S2 真机 20+20 未实跑。文档回写：计划/任务档案/issue 三件收口 + 坑档 `web-ui/plan-decision-vs-static-guard`（拍板方案与静态守阵冲突）。
