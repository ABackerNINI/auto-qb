# 26-12-01-memory-bank-kb-workstation-state-machine — 工位状态机改造立项与实施

**Status:** In Progress
**Added:** 2026-12-01
**Updated:** 2026-12-01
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

按 P0-P5 六批推进，每批内容/判据见计划 §04；本轮只完成立项与计划入库。

## 子任务状态表

| 步 | 内容 | 状态 |
|---|---|---|
| P0 | schema + 模板 + kb.new 同步建档/步骤合并 + 双格式兼容 | Open |
| P1 | kb.step / kb.state + events/checksum + 自动状态级联 + hold/blocked | Open |
| P2 | 认领链基数守卫 + kb.active 零文件扫描器 + kb.wrap 去切片写入(存量冻结只读) | Open |
| P3 | 指引改造(AGENTS.md / SKILL / 命令回执 / doc-forms / PORTING) | Open |
| P4 | 五场景本地 git 工作场景可复用测试 + 收录 task id | Open |
| P5 | 闸门接线 / 基线切片 / 评审 / 收尾 | Open |

## 进度日志

### R0 · 立档 (2026-12-01)

- 会话开工同步 64b155d3；kb.active 盘面 + 46 份档案统计 + 前次治理档案取证完成。
- 四轮 grilling D1-D23 全部拍板；五场景契约与机器区 schema 定稿；计划 26-12-01-2202 入库 Open，认领链双向补齐。
- 本轮零代码改动；P0-P5 待用户显式开工。

- 2026-12-01 22:04 四轮 grilling D1-D23 收口: 建档/步骤/翻转/门禁一体化改造计划入库 Open + 任务档案立档, 五场景契约与机器区 schema 定稿, 零代码改动
- 2026-12-01 22:17 追加改判 D24: active-context 去掉实体文件, kb.active 纯命令扫描现算(含存量冻结切片); 计划 §01/§03/§04/§06/§07 与本档同步回写, 本轮切片 26-12-01-2204 删除; 验证见 kb.check / kb.docmap / doc.caps 全绿, test.full 已复跑全绿(数字见 kb.baseline)
