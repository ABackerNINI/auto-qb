# 7170 passed + 7 skipped —— P2 工位状态机: 认领链基数 / kb.active 零写入 / kb.wrap 去切片

> 摘要: P2 改造全量复核 —— 机器区 task 与 plan/issue 双向认领基数守卫；kb.active 纯扫描现算时间流（含 Done、零写入、存量切片冻结只读）；kb.wrap 只写 task 事件不再建切片。三轮评审过检 7 条全修，终轮正确/安全/测试缺口三面零发现。
> 基线时间: 2026-12-02 05:10
**Refs:** memory-bank/tasks/26-12-01-2304-memory-bank-kb-workstation-state-machine.md

## 验收数字

- `TOTAL                                                31874  31874     0%` —— src 覆盖率总量行(本切片实测)
- 汇总行: `7170 passed, 7 skipped in 283.26s (0:04:43)`
- 环境: Windows 本机；`test.full` 经项目 task id 运行，reason 注明 P2 三轮评审收口后全量复核，未手工设置 `TMPDIR`
- 定向: `uv run python -m pytest -n 0 --no-cov -q` 三份 memory-bank 单测文件 109 passed / 副作用越界 0
- 评审: 三轮评审共 7 条过检发现全修，终轮三面零发现；`修 7 / 入池 0 / 检 7/7 / 轮 3`

## 本改动面

- `.agents/skills/memory-bank/scripts/gen_doc_map.py`: `check_task_cardinality()` 以 `_mb_rel()` 统一两侧路径口径，一个 plan/issue 最多一个 task YAML，YAML `plan/issues[]` 与 HTML 双向认领一致；坏 YAML 由 rc=1 清晰报错。
- `.agents/skills/memory-bank/scripts/gen_active_recent.py`: `collect_timeline()` 现算 task 事件 + 当前状态(含 Done) + plan/issue 状态戳 + 冻结切片；issue 状态日志按 `<li>` 日期(可带 HH:MM) + 任意描述 + 去标签后 `状态 A → B` 取多词迁移；陈旧标记只属冻结切片；所有模式零写入。
- `.agents/skills/memory-bank/scripts/wrap_session.py`: 收尾只追加 task 事件并重算 checksum，存量切片与 `.md` 档案逐字节冻结；手改/空 did/写盘失败三条拒绝路径 rc=1 且零半文件。
- `.commands/kb/config.toml`: 命令回执同步零写入与基数口径。
- 认领链: 基线通过 `**Refs:**` 认领本轮任务档案；数字只在本片出现，任务档案写「见 kb.baseline」。
