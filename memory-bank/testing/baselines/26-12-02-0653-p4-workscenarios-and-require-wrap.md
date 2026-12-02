# 7180 passed + 7 skipped —— P4 五场景本地 git 测试与只读 require-wrap 闸门面

> 摘要: P4 全量复核 —— 真实本地 git 仓库夹具覆盖计划/issue/无建档/计划外 issue 五场景与手改/漏事件/漏建档三负例，收录独立入口 test.workscenarios；评审两轮共 2 条过检发现全修，终轮正确/安全/测试缺口三面零发现。
> 基线时间: 2026-12-02 06:53
**Refs:** memory-bank/tasks/26-12-01-2304-memory-bank-kb-workstation-state-machine.md

## 验收数字

- `TOTAL                                                31914  31914     0%` —— src 覆盖率总量行(本切片实测)
- 汇总行: `7180 passed, 7 skipped in 252.00s (0:04:12)`
- 环境: Windows 本机；`test.full` 经项目 task id 运行，reason 注明 P4 两轮评审收口后全量复核，未手工设置 `TMPDIR`
- 定向: task_state 单测 22 passed；场景套件 `commands run test.workscenarios` 11 passed / 0 xfailed；副作用越界 0
- 评审: 两轮评审共 2 条过检发现全修，r2 三面零发现；`修 2 / 入池 0 / 检 2/2 / 轮 2`

## 本改动面

- `tests_workscenarios/conftest.py`: tmp_path 内真实 `git init` + 本地 identity + 首提交，最小挂载 commands 引擎、kb 包配置与 memory-bank scripts/templates/config；清空 `siblings.tasks_dirs` 防扫到真实 clone。
- `tests_workscenarios/test_workscenarios.py`: 五场景逐条覆盖机器事件与状态级联；三负例中手改/漏建档真红，漏事件由新增闸门面真红且补记账复绿；独立目录不被默认 test.quick/full 收集。
- `.agents/skills/memory-bank/scripts/task_state.py`: `kb.state --check --require-wrap` 只读闸门面，Done 任务缺 `kb.wrap` 判红并指路；常规 `--check` 语义不变，Dropped 不参与该要求。
- `.commands/test/config.toml` / `.commands/kb/config.toml`: 收录 `test.workscenarios` 入口并同步 --require-wrap 判据；命令回执未手抄进文档。
- 认领链: 基线通过 `**Refs:**` 认领本轮任务档案；数字只在本片出现，任务档案写「见 kb.baseline」。
