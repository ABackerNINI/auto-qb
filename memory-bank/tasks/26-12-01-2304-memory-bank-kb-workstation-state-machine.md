# 26-12-01-memory-bank-kb-workstation-state-machine — 工位状态机改造立项与实施

**Status:** Done
**Added:** 2026-12-01 23:04
**Updated:** 2026-12-02 23:04
**Summary:** 工位状态机改造: 计划/issue 同步建 task、机器区驱动步骤与自动翻转、提交门禁保事件、active-context 命令现算无实体文件
**Topics:** memory-bank-kb-workstation-state-machine
**Refs:** memory-bank/plans/26-12-01-2202-plan-kb-workstation-state-machine.html

## 本篇只回答

本次改造怎么落地、做到哪一步: 新计划/issue 同步建机器 task，步骤状态由命令写并自动翻转，提交门禁确保每次提交有事件，五场景用可复用测试覆盖。方案与取舍见关联计划，本档只滚动执行与验证。

## 原始请求

1. 多次遇到「计划完成不翻 Done」，之前治理过一次效果有限；还有任务不写 task。
2. 要从结构上重新设计: 新建计划同步建 task、强关联、task 结构化供机械检查、自动翻 Done。
3. 用 grilling 压测设计树，再出改造计划。
4. 额外五个典型工作场景一并纳入: 建计划→实施→提交 / 建 issue→建计划→实施→提交 / 建 issue→实施无计划→提交 / 无 issue 无计划直接修→提交 / 计划→实施→计划外 issue→提交。
5. 设计好指引，避免 agent 走老路: AGENTS.md、相关 SKILL.md、命令回执、memory-bank 文档、技能移植文档都要同步。
6. 设计本地 git 仓库可复用测试，把五个场景走一遍。

## 思考过程与决策

- 前次治理两处: 10-16 doc-status 词表守卫只拦非法值；11-01 状态漂移守卫把 46 条低置信完成断言折叠成计数，未解决「子任务全 Done 仍 In Progress」(本机实测 46 份)。
- 四轮 grilling 收口 D1-D23，逐字结论见计划 §06。关键改判: Q10 取 B(issue 出生即建 task)、Q11 取 B 并改认领口径(首步启动才翻 issue In Progress)、Q16 改回「派生视图含 Done」、Q18 完整 DoD 且 Review-Skip 已退役无逃生、Q21/Q22 取消 HTML JSON 块与纯文档豁免。
- 追加改判 D24(2026-12-01): active-context 不落实体文件，kb.active 纯命令扫描机器区 + 存量冻结切片当场出结果，零写入；kb.wrap 去切片写入，本轮已建的切片删除。
- 根因定性: 状态位是人工单件翻转，完成信号分散在叙事里，记账类文件不在评审面，收尾纪律靠文案提醒——缺「机器事实 → 状态」的因果链。
- 不变量: 建档同步、单向机器事实源、每次提交有事件、无记账豁免、新会话视图从事件现算且零文件写入。

## 实现计划

按 P0-P5 六批推进，每批内容/判据见计划 §04；P0/P1 已完成并评审收口，后续批次按序推进。

## 子任务状态表

| 步 | 内容 | 状态 |
|---|---|---|
| P0 | schema + 模板 + kb.new 同步建档/步骤合并 + 双格式兼容 | Done |
| P1 | kb.step / kb.state + events/checksum + 自动状态级联 + hold/blocked | Done |
| P2 | 认领链基数守卫 + kb.active 零文件扫描器 + kb.wrap 去切片写入(存量冻结只读) | Done |
| P3 | 指引改造(AGENTS.md / SKILL / 命令回执 / doc-forms / PORTING) | Done |
| P4 | 五场景本地 git 工作场景可复用测试 + 收录 task id | Done |
| P5 | 闸门接线 / 基线切片 / 评审 / 收尾 | Done |

## 进度日志

### R0 · 立档 (2026-12-01)

- 会话开工同步 64b155d3；kb.active 盘面 + 46 份档案统计 + 前次治理档案取证完成。
- 四轮 grilling D1-D23 全部拍板；五场景契约与机器区 schema 定稿；计划 26-12-01-2202 入库 Open，认领链双向补齐。
- 本轮零代码改动；P0-P5 待用户显式开工。

- 2026-12-01 22:04 四轮 grilling D1-D23 收口: 建档/步骤/翻转/门禁一体化改造计划入库 Open + 任务档案立档, 五场景契约与机器区 schema 定稿, 零代码改动
- 2026-12-01 22:17 追加改判 D24: active-context 去掉实体文件, kb.active 纯命令扫描现算(含存量冻结切片); 计划 §01/§03/§04/§06/§07 与本档同步回写, 本轮切片 26-12-01-2204 删除; 验证见 kb.check / kb.docmap / doc.caps 全绿, test.full 已复跑全绿(数字见 kb.baseline)

### R1 · P0 实施与收口 (2026-12-02 00:26)

- 机器区 task YAML schema 单点 `scripts/task_yaml.py` 落地: 九字段、step id 合并、checksum、宽松只读视图与双向认领链读取；存量 `.md` 只读冻结，新建默认 `.yaml`，`--legacy-md` 保留旧格式回归。
- `kb.new` 在建 plan 时默认同 topic 原子建/并 task（`--steps` 定义真步骤，`--no-task "理由"` 显式豁免），建 issue 时建带 `verify` 占位步骤的 task；refs 校验、主件落盘、伴随 task 落盘顺序固定，拒绝运行不留孤儿或半状态。
- `gen_doc_map` 双格式读入 task，`plan`/`issues` 字段进认领链；坏 task YAML 由 rc=1 清晰问题行拦住，不栈崩；task 档案四词表与 HTML 五词表分域校验。
- 评审四轮: 首轮 10 条、r2 1 条、r3 4 条，共 15 条过检发现全部修完；r4 正确/安全/测试缺口三面零发现。规模 1312 行，`修 15 / 入池 0 / 检 15/15 / 轮 4 / 基 86a7b425b4c6`。
- 验证: 定向 28 绿、`test.quick` 7075 passed / 2 skipped、`ship.gate` 全绿、`kb.docmap` 全绿、`kb.check` 8/8 且两项存量债务只告警、`doc.caps` 两项存量债务只告警；摩擦与绕路记录见 `tmp-analysis/kb-workstation-friction.md`。

### R2 · P1 实施与收口 (2026-12-02 01:48)

- 新增 `scripts/task_state.py`: `kb.step` 原子写 step/events/checksum 并级联关联 plan/issue；`kb.state --check` 只读体检 checksum、事件形态、终态证据与级联一致性，`--hold/--clear-hold` 写自己的 bookkeeping 事件，`--fix` 明确拒绝洗白手改。进度状态派生单点 `task_yaml.progress_status()`。
- 自动状态机: 首步离开 open 翻 In Progress；全 step done 且有证据、无 hold 时自动 Done；blocked/hold 保持 In Progress；已 Done 的任务可再设 hold 回到 In Progress，实现「正式完成但有意挂起」的语义。
- 安全与一致性: 所有写入路径对手改 checksum fail-fast；关联文档路径限制在 memory-bank 的 plans/reports/issues 直属层；issue 日志节预检有界且不落半文件；级联日志按真实命令标注来源。
- 终态分域: task YAML 仅 `kb.status ... Dropped` 显式终态（写事件+checksum），`Done/Open/In Progress/Superseded` 全部拒绝；plan/issue HTML 保留 `Superseded`/`Dropped` 终态入口。
- 评审两轮（远端推进后锚点 d57937a1）: 共 7 条过检发现全修完，终轮正确/安全/测试缺口三面零发现。规模 1369 行，`修 7 / 入池 0 / 检 7/7 / 轮 2 / 基 bd72381155ee`。
- 验证: 定向 49 绿、`test.quick` 7096 passed / 2 skipped、`ship.gate` / `kb.docmap` / `kb.check` / `doc.caps` 全绿（两项存量债务只告警）；摩擦与绕路续记见 `tmp-analysis/kb-workstation-friction.md`。

### R3 · P2 实施与收口 (2026-12-02 05:10)

- 认领链基数守卫落地: `gen_doc_map.check_task_cardinality()` 用 `_mb_rel()` 统一两侧路径口径，每个 plan/issue 最多一个 task YAML，YAML `plan/issues[]` 与 HTML 双向认领一致；红绿用例覆盖多 ref、缺回指、未声明与基数冲突四支。
- `kb.active` 改为纯读现算时间流: task 事件 + 当前状态(含 Done)、plan/issue 状态戳、冻结存量切片同源倒序；issue 日志解析兼容真实格式(日期可带时分/任意描述/HTML 标签/多词状态)；`--all`/`-n`/`--check` 全部零写入，陈旧标记只打在切片。
- `kb.wrap` 去掉切片与 `.md` 写路径: 只追加 task 事件并重算 checksum，存量档案逐字节冻结；手改 checksum、空 did、写盘失败三条拒绝路径 rc=1 且零半文件。
- 评审三轮共 7 条过检发现全修完(r1 六条 / r2 F7 真实日志正则 / r3 正确·安全·测试缺口三面零发现)。终轮 reviewer 回话因网络中断丢失但磁盘产物已齐，主会话按磁盘补交测试缺口面空集、外部锚 post 复验 PASS 后 ingest，计数 `修 7 / 入池 0 / 检 7/7 / 轮 3`。
- 验证: 定向 109 绿、`test.full` 全量绿(数字见 kb.baseline 新切片 26-12-02-0510)、`kb.docmap` / `kb.check` / `doc.caps` 全绿(两项存量债务只告警)；摩擦与绕路续记见 `tmp-analysis/kb-workstation-friction.md`。

### R4 · P3 实施与收口 (2026-12-02 05:55)

- 指引口径改造落地 11 份文件: AGENTS.md(DoD「只要有修改就 DoD」+ 机器派生认领 + kb.wrap 只写 task 事件)、create-issue/memory-bank/code-review 三份 SKILL 与 PORTING、kb 包 config.toml 与 minimal 模板、两份 doc-forms；`rg` 扫旧口径零命中。
- 两轮评审共 3 条过检发现全修完: 主要一条是「无记账豁免」与提交闸门 0 行静默窗的口径冲突 —— 指引改为「流程义务 = 完整 DoD，机械短路 = 0 行无 trailer 静默放行，纯记账 0 行批别写 Review trailer 触发全链」；另两条清掉残留的「可评行数」判据与给新 `.yaml` 误指 `Summary` 字段。终轮三面零发现，计数 `修 3 / 入池 0 / 检 3/3 / 轮 2`。
- 验证: 定向 91 绿、`test.full` 全量绿(数字见 kb.baseline 新切片 26-12-02-0555)、`ship.gate` / `doc.drift` / `doc.caps` / `kb.docmap` / `kb.check` 全绿(两项存量债务只告警)；摩擦与绕路续记见 `tmp-analysis/kb-workstation-friction.md`。

### R5 · P4 实施与收口 (2026-12-02 06:53)

- 五场景本地 git 工作场景测试落地: tmp_path 真 `git init` 工位 + 真实命令引擎与脚本，覆盖建计划→实施→提交、issue→计划→实施同 topic 复用 task、issue 无计划直接修、无建档直改、计划外 issue hold 不误翻主线；收录独立入口 `test.workscenarios`，默认 test.quick/full 不收。
- 评审两轮共 2 条过检发现全修完: F1 原 strict xfail 走裸 git commit 永不变 XPASS，改为无 task 时 `kb.state --check <topic>` 真红并指路 kb.new；F2 漏事件负例原恒绿，新增只读闸门面 `kb.state --check --require-wrap` 让 Done 缺 kb.wrap 真红、补记账复绿；常规 --check 语义不变。终轮三面零发现，计数 `修 2 / 入池 0 / 检 2/2 / 轮 2`。
- 验证: 定向 22 绿 + 场景套件 11 绿 / 0 xfailed、`test.full` 全量绿(数字见 kb.baseline 新切片 26-12-02-0653)、`ship.gate` / `dev.fmt` / `kb.docmap` / `kb.check` 全绿(两项存量债务只告警)；摩擦与绕路续记见 `tmp-analysis/kb-workstation-friction.md`。

### R6 · P5 闸门接线与存量清单 (2026-12-02 07:05)

- 新增只读提交闸门 `commands run kb.gate`: 按本次改动清单判「无关联 task 机器 YAML 且无存量 .md 档案」红(D15)、「有机器区改动但无本次新已知事件」红；P4 的 `kb.state --check --require-wrap` 只读检查面直接复用；失败只给下一步指路，零写入。
- 存量兼容: 存量 `tasks/*.md` 参与即走清单通路、不批量改、不判红；`commands run kb.legacy` 给总数与「子任务全 Done 仍 In Progress」抽样路径，只读现算。以上状态与 P0-P5 步骤表不动。
- 验证与摩擦续记见 `tmp-analysis/kb-workstation-friction.md` P5 段；测试数字见 kb.baseline 最新切片。

### R7 · P5 r1 评审修正 (2026-12-02 07:50)

- 七条过检发现全修: `--safety` 哨兵收窄为精确裸探针; HEAD 存在性/事件基线改三态 fail-closed(用 `git ls-tree -z` 正向区分缺路径); 手改 YAML 诊断脱敏; 真仓存量用例先把 `.md` 提交进 HEAD 再改工作树; `--all` 清单展开补红绿守阵。另补 6 条回归单测钉住上述分支。
- 摩擦与绕路: `git cat-file -e` 对缺路径返回 128 而非 1, 初版三态会把新档误判成读失败, 已换 `git ls-tree -z`; ship.gate 首跑因裸 `python` 缺 PyYAML 假红, 置顶 `.venv/Scripts` 后 11 条闸门全绿。未放宽闸门、未给任何写盘路径、未迁存量档案/切片。
- 当前验证: 定向单测 16/16、场景套件 13/13; ship.gate 全绿。复评、全量测试、基线切片与提交待收口。

### R8 · P5 终轮复评与整体验收 (2026-12-02 07:59)

- r2/r3 复评三面零新增: F1-F7 逐条闭合, 两轮 post 外部锚均校验 PASS, `修 7 / 入池 0 / 检 7/7 / 轮 3`; r3 专门复核最终状态翻转与基线切片, 自检通道因增量 212 行且触安全敏感面关闭, 已走完整复评。
- 全量复核 `7196 passed, 7 skipped`、覆盖率总量 31914; 场景套件 13/13、闸门单测 16/16、`ship.gate` 11 条闸门全绿; `kb.check` / `doc.caps` / `doc.drift` / `dev.fmt` 全绿(切片 126/120 与 flaky-ledger 9144/8000 两项存量债务照旧只告警)。
- 基线切片 `memory-bank/testing/baselines/26-12-02-0758-p5-commit-gate-and-fail-closed.md` 已入库并认领本档; 计划与任务档案状态同步翻 Done, P0-P5 全部完成。
- 未做存量批量迁移: 446 份 `.md` 档案与 126 份冻结切片仍只读, `kb.legacy` 只出清单; 两项 cap 债务另开会话清理。
