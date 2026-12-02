# 7196 passed + 7 skipped —— P5 只读提交闸门、fail-closed 基线与存量清单

> 摘要: P5 全量复核 —— 无档案提交硬拦、机器区本次事件判据、P4 `require-wrap` 检查面复用与存量 `.md` 只读清单落地；评审两轮共 7 条过检发现全修，终轮正确/安全/测试缺口三面零发现。
> 基线时间: 2026-12-02 07:58
**Refs:** memory-bank/tasks/26-12-01-2304-memory-bank-kb-workstation-state-machine.md

## 验收数字

- `TOTAL                                                31914  31914     0%` —— src 覆盖率总量行(本切片实测)
- 汇总行: `7196 passed, 7 skipped in 214.65s (0:03:34)`
- 环境: Windows 本机；`test.full` 经项目 task id 运行，reason 注明 P5 r1 七条评审发现修复后全量复核，未手工设置 `TMPDIR`
- 定向: `test_memory_bank_commit_gate` 16 passed；`test.workscenarios` 13 passed；副作用越界 0
- 闸门: `ship.gate` 全绿(命中 11 条 / 执行 20 条命令 / 略过 1 条消息依赖闸门)
- 评审: 两轮共 7 条过检发现全修，r2 三面零发现；`修 7 / 入池 0 / 检 7/7 / 轮 2`

## 本改动面

- `.agents/skills/memory-bank/scripts/check_commit_gate.py`: 只读 `check` / `inventory` 两模式；改动必须关联 task YAML 或 HEAD 已冻结的存量 `.md`，机器区还须有相对 HEAD 的新已知事件；复用 `kb.state --check --require-wrap`；HEAD 存在性与事件基线三态 fail-closed；诊断脱敏。
- `.commands/kb/config.toml` / `.commands/my-commit-flow/.my-commit-flow.toml`: 收录 `kb.gate` / `kb.legacy`，聚合闸门 `match=[""]`、`shard=false`，每次提交看完整改动清单。
- `tests/unit/test_memory_bank_commit_gate.py`: 16 条守阵覆盖无档案红、无事件红、新事件绿、漏 wrap 红、存量清单、精确 `--safety` 哨兵、HEAD 三态、读失败 fail-closed、脱敏与 `--all` 展开。
- `tests_workscenarios/test_workscenarios.py`: 真 git 仓两条闸门用例 —— 无档案红；legacy `.md` 先入 HEAD 再改工作树出清单，机器区本次事件绿。
- `.agents/skills/memory-bank/references/kb-structure.md`: 脚本职责表补 `check_commit_gate.py` 一行；认领链: 基线通过 `**Refs:**` 认领本轮任务档案。
