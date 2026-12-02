# 7170 passed + 7 skipped —— P3 工位状态机指引口径改造

> 摘要: P3 全量复核 —— AGENTS.md / create-issue·memory-bank·code-review SKILL / kb 命令回执 / doc-forms / PORTING 同步机器状态机口径: issue 出生建 task 且保持 Open、首步启动才自动 In Progress；kb.wrap 只写 task 事件、kb.active 零写入现算；完整 DoD 无 Review-Skip。两轮评审共 3 条过检发现全修，终轮三面零发现。
> 基线时间: 2026-12-02 05:55
**Refs:** memory-bank/tasks/26-12-01-2304-memory-bank-kb-workstation-state-machine.md

## 验收数字

- `TOTAL                                                31874  31874     0%` —— src 覆盖率总量行(本切片实测)
- 汇总行: `7170 passed, 7 skipped in 279.79s (0:04:39)`
- 环境: Windows 本机；`test.full` 经项目 task id 运行，reason 注明 P3 两轮评审收口后全量复核，未手工设置 `TMPDIR`
- 定向: `uv run python -m pytest -n 0 --no-cov -q` 两份 memory-bank 单测文件 91 passed / 副作用越界 0
- 评审: 两轮评审共 3 条过检发现全修，r2 正确/安全/测试缺口三面零发现；`修 3 / 入池 0 / 检 3/3 / 轮 2`

## 本改动面

- `AGENTS.md`: 收尾 DoD 改为「只要有修改就 DoD」、Review-Skip 无免评通道；黄金法则 7 改为机器派生认领口径；kb.wrap 只写 task 事件，最近改动看 kb.active。
- `create-issue` / `memory-bank` / `code-review` 三份 SKILL 与对应 PORTING: 同步 kb.new 同步建档、kb.step 级联、kb.state 体检、零写入视图与冻结存量口径；新 `.yaml` 不塞 `.md` 专属 `Summary` 字段。
- `.commands/kb/config.toml` 与 `config.minimal.toml`: kb.new / kb.status / kb.bump 回执补齐新口径，不回退 P2 已改对的 kb.active / kb.step / kb.state / kb.wrap。
- `templates/doc-forms.md` 与 `memory-bank/conventions/doc-forms.md`: 四工位形态协议同步机器区字段与冻结面约束；cap 回削到 7927/8000，未抬阈值。
- 认领链: 基线通过 `**Refs:**` 认领本轮任务档案；数字只在本片出现，任务档案写「见 kb.baseline」。
