# 26-11-28-docs-agent-docs-slim — 全库 agent 文档瘦身: skill 12 件+常青文档 27 件

**Status:** Done
**Added:** 2026-11-28 21:08
**Updated:** 2026-11-29 21:08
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
- 执行流(2026-11-29 用户改定, 细化 D9 提交口径): 主会话只委派与总结, 施工全部派子智能体; 全程本地分支 docs-agent-docs-slim(无远端, 子智能体免 sync), 每件完成后只读评审+`ship.commit --no-push` 本地提交, 全部完成后 rebase 回本地 develop; 推送由用户显式触发后执行(触发词口径单点 AGENTS.md「提交/PR」节)。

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
| S1 | B1 机检硬化+T0 三件(memory-bank/code-review/gitmoji) | Done(2026-11-29) |
| S2 | B2 T1 五件(create-issue/commands/release/scope-guard/deps-upgrade) | Done(2026-11-29) |
| S3 | B3 T2 四件(mutation-testing/docs-sync-audit/test-gap-audit/pytest-coverage) | Done(2026-11-29) |
| S4 | B4 常青逐族+doc.caps --strict 收口 | Done(2026-11-29) |

## 进度日志

### R0 · 立档 (2026-11-28)

立项轮: agent-docs 巡检+瘦身六步盘面实测(12 件 94,894+常青 27 件 141,310, caps 全绿零债务)+grilling 一轮九问拍板 D1-D9+计划 26-11-28-2037 入库 Open(含 B1 SKILL_CAPS 锁值表 13 件)+issue 26-11-28-1931 认领链双向补链; 评审 2 轮(轮 1 检 4/4: 1 minor 锁值算术+3 nit 铁律引文, 全修; 轮 2 复评零发现防回退 4/4), 零 actionable; 零代码改动; 纯文档立项轮无功能落地, 真机轨不适用。

- 2026-11-28 21:02 立项轮: 盘面实测(自建 skill 12 件 94,894+常青 27 件 141,310, caps 全绿零债务)+grilling 一轮九问拍板 D1-D9+计划 26-11-28-2037 入库 Open(B1 SKILL_CAPS 锁值表+四批施工)+issue 26-11-28-1931 认领链双向补链; 评审 2 轮(4 发现全修, 复评零发现)零 actionable; 零代码改动

- 2026-11-29 00:37 B1 批四件落地: 机检硬化 13 件入册 SKILL_CAPS 锁值(issue 1931 Done)+T0 三件瘦身(memory-bank 11093→9993 / code-review 11657→9586 checklist 外置 CHECKLIST.md / gitmoji 7094→1935 去外来基因), cap 随瘦下调(11500/11100/2300)+新增值级守卫 test_skill_caps_values_are_locked 钉全表; 每件评审至零 actionable(全能/分面 2-4 轮); 存量漂移 6 处入池 issue 26-11-28-2317, B1-a 伴生标签随批修正; 局部提交 2eb4e949/2b04f983/6c1809b2/ab611294 随本专题入库

- 2026-11-29 04:45 B2 批两件落地: create-issue 6406→5305(step 3 补 kb.ref/计划双路机械面, 反模式 8→4)+scope-guard 1566→1445(巡检), cap 6200/1700; commands/release/deps-upgrade 巡检式瘦身 2578/2863/3159, cap 3000/3300/3700; 分面评审各至零 actionable(B2-a major 1 修, B2-b 双面零发现); 环境面: 四 clone 并发机载致闸门假红, 用户授权 ship/test timeout 抬 1200, 新坑 pitfalls/testing/multi-clone-gate-load; 存量漂移 7 处+守卫缺口 1 处入池 issue 26-11-28-2317; 局部提交 6c2affc3/aeccd6e3 随本专题入库

- 2026-11-29 07:28 B3 批三件落地: mutation-testing 20061→14230(-29%,指针归位式外置+反模式整删,cap 16800)+test-gap-audit 13585→12190(references 骨架 2 件,cap 13900)+pytest-coverage 1126→1057(理由化不建骨架,cap 1300 不动)+docs-sync-audit 13243→11801(骨架 2 件,cap 13600); 分面评审各至零 actionable; 闸门链 timeout 值级守卫 test_gate_timeouts 新增(用户授权链路钉 1200); 多 clone 负载坑档入库; 存量漂移 8 处+守卫缺口 2 处入池 issue 26-11-28-2317; 局部提交 1eb1cb1e/96340690/4369adac 随本专题入库

- 2026-11-29 10:08 B4 批四件落地: conventions 40609→39081+testing 大件 4 件 31610→30856+testing 其余 8 件 32381→29976+architecture 32241→31654(3 件零改动合法)+projectbrief/README 4421/1373; 抽样核对抓 8 条漂移全入池; 远端 develop 合并(rebase, 冲突唯一=code-review SKILL 取远端新版 13098 字符)后改用新评审流程(findings 台账 ingest/disp/brief 全程+比例化自查闭合首用过闸); 评审发现清单累计 28 条=25 漂移+2 守卫缺口+1 代码侧; 旧 hash 映射: rebase 前 2eb4e949/2b04f983/6c1809b2/ab611294/6c2affc3/aeccd6e3/1eb1cb1e/96340690/4369adac/2f3b5574/f3769f64/a66a0218 → rebase 后按同序重放(基 2b4b1a51→f9f3ec6f), 历史行内旧 hash 以本行映射为准; B4-c nit 留痕: s5 附件 -93% 系字节对推算非字面(findings F5)

- 2026-11-29 16:51 收口: plan 翻 Done(R2 收口行)+档案 S4/Status Done+基线切片 26-11-29-1650(test.full 469.78s, 首跑败于 _clean_stale TOCTOU 竞态已清 112 过期目录, 竞态待入池)+doc.caps --strict 零债务(code-review cap 15100 用户授权)+CHECKLIST.md 孤儿件删除; 接缝终审 2 条全修自查闭合(计划总账改复算值 79654/136051; gitmoji 旧 hash 改提交指称); review: F1(计划总账)修复=计划 HTML:217 复算值落位/grep 79654 过; F2(gitmoji 旧 hash)修复=SKILL.md:63 改提交指称/grep 2b04f983 清零; B4-c nit 留痕(s5 附件 -93% 字节对推算)

- 2026-11-29 17:02 push 补记: ship.push 内联同步撞远端再进 3 笔(并行 clone), 14 笔自动重放 04cf2464→87ad71df 推送成功(保线性); R4 行映射按序引用仍准, 基点由 f9f3ec6f 前移至新远端 tip, 终态以 git log 为准
