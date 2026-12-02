# 26-11-29-docs-doc-drift-slimming-fix — 认领修复 issue 2317: 瘦身施工入池存量漂移 28 项

**Status:** Done
**Added:** 2026-11-29 21:12
**Updated:** 2026-11-30 21:12
**Summary:** 认领修复 issue 2317 的 28 项存量漂移(25 文档漂移+2 守卫缺口+1 代码侧 docstring): 分 5 批实施+逐批评审收口+接缝终审收口(2 minor 修+复评 r3 零发现), issue 翻 Done; 面外新发现 7 项入池汇总件; 收尾 DoD 全链(坑档/flaky 台账/机检电池/基线/切片)随本专题入库
**Topics:** docs-doc-drift-slimming-fix
**Refs:** memory-bank/issues/26-11-28-2317-docs-doc-drift-slimming-found.html, memory-bank/issues/26-11-29-2032-docs-doc-drift-slimming-residual.html

## 本篇只回答

认领修复 issue 26-11-28-2317(瘦身施工入池的存量漂移 28 项)怎么修、怎么验; 28 项处置映射与收口判据单点在 issue 件 §04 收口日志, 本档案只记执行分工与验证。

## 原始请求

1. 认领修复 issue 26-11-28-2317, 分 5 批实施+评审收口; 条 2 经查远端 develop 已先行修掉, 跳过。
2. 用户拍板 4 项(已留痕 issue 日志): 条 6=纠正用法(📈 按官方语义)、条 8=改引用(5 处指冻结计划 26-09-22-2318)、条 10=完整收口(清点→扩 SCAN_DIRS→修复)、条 28=补上(依赖枚举补 requests)。
3. 分支 doc-drift-slimming-found 本地作业; 收尾 DoD 全链由收尾会话执行且不 commit; 接缝终审+提交+合回本地 develop 由主会话接手(S7)。

## 思考过程与决策

- 批次切面按受影响文档族分: 批1 skill 面 / 批2 memory-bank 面 / 批3 testing 面 / 批4 守卫+代码侧 / 批5 条 10 完整收口 —— 每批一次本地提交+逐批评审至零 actionable。
- 条 10 按「清点存量坏链→扩扫描面→修复」顺序收口: 扩围前先清点 .agents/skills 存量坏链(实测 36 处属第三方移植语料上游死链, FROZEN_SKILL_SUBTREES 整子树冻结排除 —— 与 plans/reports 的「历史留档例外」同哲学, 不改写第三方内容), 首方坏链 2 处实修。
- 批1 评审撞出 cap 锁值违规(87ad71df 按过期测量算锁欠 52 字符): 按锁值瘦内容收回 15100 锁内, 不抬锁值 —— 锁值语义是上限不是配额; 拍板留痕补进 issue 日志。
- 批2 评审批次空轮重派踩出 verify 轮次锚定坑(r1 空轮未先落 void 就重派, r2 被误 void, r1 僵尸卡死 counts) → 新坑档 pitfalls/kb/review-void-before-redispatch.md(动作口径: void 先于 dispatch)。
- 修复轮评审新撞见的面外缺陷 7 项按 scope-guard 入池汇总件 26-11-29-2032-docs-doc-drift-slimming-residual(与 issue 2317 同专题 agent-docs-slim, 双向补链), 不混入本任务范围。

## 实现计划

5 批, 每批六步: 施工→rg 双向回验→机检→只读评审→处置→收口; 批次与条目映射单点在 issue 2317 §04 收口日志:

- 批1 e46fcb26: skill 面条 1/3/4/6/8/9(条 2 远端已修跳过)
- 批2 6a5ff965: memory-bank 面条 5/11-14/21-25/27/28
- 批3 15533400: testing 面条 15-20
- 批4 09db7866: 条 7 create-issue 类型表守卫断言(红绿三验)+条 26 taskqueue 类 docstring kind 五种真值
- 批5 61f30cc7: 条 10 完整收口(doc.links 扩围 .agents/skills+冻结第三方语料排除+首方坏链实修)

## 子任务状态表

| 步 | 内容 | 状态 |
|---|---|---|
| S1 | 批1 skill 面 6 项(e46fcb26)+评审 2 轮分面收口(检 2/2 修 2, 复评零发现) | Done(2026-11-29) |
| S2 | 批2 memory-bank 面 12 项(6a5ff965)+评审收口(检 1/1, 入池 1) | Done(2026-11-29) |
| S3 | 批3 testing 面 6 项(15533400)+评审零发现(检 0/0) | Done(2026-11-29) |
| S4 | 批4 条 7 守卫断言+条 26 docstring(09db7866)+评审零发现(检 0/0) | Done(2026-11-29) |
| S5 | 批5 条 10 完整收口(61f30cc7)+评审收口(检 1/1, 1 nit 留痕不修) | Done(2026-11-29) |
| S6 | 收尾 DoD 全链: 汇总件入池+issue 翻 Done+回写检查+坑档+flaky 台账+机检电池+基线+切片+立档 | Done(2026-11-29) |
| S7 | 接缝终审完成: 两面 2 条 minor(ascii 坑档复发 4 批号/汇总件条 22 误写条 24)已修+复评 r3 两面零发现(counts 修 2/检 2/2/轮 2); 提交与合回 develop 随本收口提交由主会话落地 | Done(2026-11-29) |

## 进度日志

### R0 · 立档 (2026-11-29)

- 2026-11-29 认领轮: 28 项分 5 批全部落地(映射见实现计划), 每批评审至零 actionable; 收尾 DoD 全链 —— 面外 7 项入池 26-11-29-2032(双向补链), issue 2317 翻 Done(收口判据留痕其 §04), 新坑档 review-void-before-redispatch(批2 实证), 坑档 ascii-circled-digits 复发 4(批4 守卫红一次即改), flaky 台账登记 test_web_commands_reannounce 疑似 flake(留观察), 代码事实回写检查结论=无需改(taskqueue docstring 修后与 main-loop-queue.md「kind 五种」一致; doc.links 扩围无既有事实表述受影响), 基线切片与机检电池见收尾行。

- 2026-11-29 20:43 认领修复 issue 2317 五批修完(28 项: 25 漂移+2 守卫缺口+1 代码 docstring, 条 2 远端已修跳过, 4 项用户拍板全执行)+条 10 doc.links 扩围收口; 逐批评审至零 actionable(批1 检 2/2 修 2, 批2 检 1/1 入池 1, 批3/4 零发现, 批5 检 1/1 nit 留痕); 面外 7 项入池汇总件 26-11-29-2032(双向补链)+issue 2317 翻 Done; 新坑档 review-void-before-redispatch(批2 空轮重派实证)+ascii 坑复发 4+flaky 台账登记 reannounce 疑似 flake 留观察; 机检电池绿(cap 债务 1 项转告)+test.full 全绿见 kb.baseline

- 2026-11-29 21:11 接缝终审收口: 两面 2 条 minor(ascii 坑档复发 4 批号 批3→批4 / 汇总件 2032 条 22 误写条 24)修复改毕(档案 R0 同源错号一并订正), 复评 r3 两面零发现(counts 修 2/检 2/2/轮 2); 档案 Status 翻 Done(工作完成未 push 先例同口径), 提交与合回 develop 随本收口提交由主会话落地

- 2026-11-30 00:58 认领修复汇总件 26-11-29-2032 的 7 项处置(条1-4 文档文本修/条5 退役档案 31 坏链留观察/条6 collect_files 双扫去重+守卫/条7 reannounce 15 轮采样未复现留观察): 3 笔本地提交+issue 2032 翻 Done+挂接档案随专题入库
