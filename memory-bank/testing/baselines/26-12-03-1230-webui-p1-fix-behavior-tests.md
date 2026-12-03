# 7210 passed + 7 skipped —— WEB UI P1 新增行为补测试覆盖: 三条静态守阵红验后全量复核

> 摘要: WEB UI P1 新增行为补测试覆盖: 三条静态守阵红验后全量复核
> 基线时间: 2026-12-03 12:30
**Refs:** memory-bank/tasks/26-12-03-0351-webui-p1-fix-behavior-tests.yaml

## 验收数字

- `TOTAL                                                31919  31919     0%` —— src 覆盖率总量行(本切片实测)
- 汇总行: `7210 passed, 7 skipped in 231.11s (0:03:51)`
- 环境: Windows 本机；`test.full` 经项目 task id 运行，reason 为 "WEB UI P1 新增行为补测试覆盖: 三条静态守阵红验后全量复核"；未手工设置 `TMPDIR`
- 定向: `test.one` 单文件 3 passed；三条守阵逐条 monkeypatch 回退目标行为后均判红（未改生产源码）
- 机检: 三处新守阵只新增测试文件，未改 WebUI 产品代码，未触发前端 e2e/真机轨

## 本改动面

- `tests/unit/test_webui_p1_fix_behavior_tests.py`: 新增三条静态守阵 —— dialog-shell 关闭钮 aria-label 与 title 禁令、_openModal 的 danger 分支焦点落取消并 return（非 danger 仍落 modalOk）、recheck 在途条经 _runningToast 建句柄且成功/失败与发送异常三路收口；头部测试计划同步登记三条
- `memory-bank/testing/baselines/26-12-03-1230-webui-p1-fix-behavior-tests.md`: 本切片，实测数字誊写一处
