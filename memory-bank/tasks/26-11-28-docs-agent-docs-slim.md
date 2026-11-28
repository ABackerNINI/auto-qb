# 26-11-28-docs-agent-docs-slim — 全库 agent 文档瘦身: skill 12 件+常青文档 27 件

**Status:** In Progress
**Added:** 2026-11-28
**Updated:** 2026-11-28
**Summary:** 全库 agent 文档瘦身: skill 12 件+常青文档 27 件
**Topics:** docs-agent-docs-slim
**Refs:** memory-bank/plans/26-11-28-2037-plan-agent-docs-slim.html, memory-bank/issues/26-11-28-1931-test-caps-agent-docs-skill.html, memory-bank/issues/26-11-28-2317-docs-doc-drift-slimming-found.html

## 本篇只回答

全库其余 agent 文档怎么瘦、怎么锁: 项目自建 skill 12 件(加载税面)瘦身后全量入册 SKILL_CAPS, 常青文档 27 件巡检式瘦身, 分 B1-B4 四批施工。方案与拍板单点在计划 26-11-28-2037, 本档案只记执行与验证。

## 原始请求

1. 「使用agent-docs技能对现存的文档进行瘦身，摸牌一下要动哪些文档，怎么改等等，grilling然后出一个计划。可参考26-11-28-1705-plan-agents-md-slim.html」
2. 计划过闸后用户指令「提交」(commit+push 一次走完)。

## 思考过程与决策

- 盘面(800fbb21 实测): doc.caps 全绿零债务, 本轮瘦的不是债, 是 skill 每次调用整读的加载税; SKILL_CAPS 仅罩 2 件, 其余 10 件增长对机检静默(issue 26-11-28-1931)。
- grilling 一轮九问, 拍板 D1-D9 全记录在计划 §06。要点: 目标=①skill 加载税为主(D1); grilling 归外来件、agent-docs 上轮已产免瘦(D2); 外来装配件不动, 判据「纯英文=外来」(D3); 常青轻量巡检不重组(D4); pitfalls/HANDOFF/人类面全出局(D5-D7); 机检硬化先锁后瘦(D8); 四批施工+批准后开工(D9)。
- 计划: memory-bank/plans/26-11-28-2037-plan-agent-docs-slim.html(评审 2 轮 4 发现全修零 actionable, 见进度日志)。

## 实现计划

四批, 细节单点在计划 §03/§04(每批六步: 盘面→施工图→施工→rg 双向回验→机检→评审收尾):

- B1 机检硬化+T0: 认领 issue 26-11-28-1931(agent-docs 入册 4000 档); 13 件入册锁值(现值+15%); 瘦 memory-bank/code-review/gitmoji。
- B2 T1: create-issue/commands/release/scope-guard/deps-upgrade。
- B3 T2: mutation-testing/docs-sync-audit/test-gap-audit/pytest-coverage(references/ 为 0 的三件补骨架)。
- B4 常青逐族: conventions 8 → testing 12 → architecture 6+projectbrief; 收口 doc.caps --strict。

## 子任务状态表

| 步 | 内容 | 状态 |
|---|---|---|
| S0 | 立项轮: 盘面+grilling+计划入库 Open+评审收口 | Done(2026-11-28) |
| S1 | B1 机检硬化+T0 三件(memory-bank/code-review/gitmoji) | Open |
| S2 | B2 T1 五件(create-issue/commands/release/scope-guard/deps-upgrade) | Open |
| S3 | B3 T2 四件(mutation-testing/docs-sync-audit/test-gap-audit/pytest-coverage) | Open |
| S4 | B4 常青逐族+doc.caps --strict 收口 | Open |

## 进度日志

### R0 · 立档 (2026-11-28)

立项轮: agent-docs 巡检+瘦身六步盘面实测(12 件 94,894+常青 27 件 141,310, caps 全绿零债务)+grilling 一轮九问拍板 D1-D9+计划 26-11-28-2037 入库 Open(含 B1 SKILL_CAPS 锁值表 13 件)+issue 26-11-28-1931 认领链双向补链; 评审 2 轮(轮 1 检 4/4: 1 minor 锁值算术+3 nit 铁律引文, 全修; 轮 2 复评零发现防回退 4/4), 零 actionable; 零代码改动; 纯文档立项轮无功能落地, 真机轨不适用。

- 2026-11-28 21:02 立项轮: 盘面实测(自建 skill 12 件 94,894+常青 27 件 141,310, caps 全绿零债务)+grilling 一轮九问拍板 D1-D9+计划 26-11-28-2037 入库 Open(B1 SKILL_CAPS 锁值表+四批施工)+issue 26-11-28-1931 认领链双向补链; 评审 2 轮(4 发现全修, 复评零发现)零 actionable; 零代码改动
