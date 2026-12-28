# PORTING — create-issue(自制: 计划外问题入池)

轨道移植 runbook 单点: [memory-bank/references/PORTING.md](../../memory-bank/references/PORTING.md) —— 双场景详版/配置落点/回落语义一律以它为准, 本件不复制, 只声明本 skill 的依赖面(照实核实)。

| 依赖面 | 内容 |
|---|---|
| 数据件 | issues 池目录 `memory-bank/issues/`(路径固定, 随 KB 骨架建); HTML 模板与脚本已并入 memory-bank skill(建件 `kb.new issue` 派生, 本目录无脚本) |
| 配置键 | 本 skill 无自有配置; 类型枚举(8 类)单点 = memory-bank skill `scripts/_common.py` 的 `TYPES`; 翻状态走 `kb.status`(词表校验同源) |
| 可选守卫 | 认领链守卫 `gen_doc_map --check`(认领后必须回填 `doc-refs` 反向声明; 显式挂载走 `kb.docmap`, 勿默认移植 —— runbook「可选守卫」清单第二条) |
| 其它 | 随整套 memory bank 走(2026-11-07 D2 拍板, 本 skill 不单飞); 判定"该不该修"的搭档 = scope-guard skill; issue 出生同步建独立 task(key=slug, issues=[自己], verify 占位, steps_provisional true) 并保持 `Open`, 共享只由 plan --issues/--task-key 显式认领, 首步启动才机器派生 `In Progress`, 无需 agent 认领 |

## 需要哪些别的单元 (单拷即可复现)

- **通用单元**: memory-bank skill(建件/翻状态/认领链的机械面) + commands 引擎。本目录零脚本零配置, 拷走即得。
- **项目侧工具(不随本单元移植)**: 无 —— issues 池与任务档案随目标项目 KB 骨架走。

- **新项目绿地**: 随 runbook 清单表 #1 一并带走, 无独立动作; 首条 issue 用 `kb.new issue` 冒烟。
- **开发中途存量(重点)**: 项目已有 issues 目录则原样沿用(查重靠时间戳 slug 与 grep, 无索引可重建), 只需把建件/翻状态 task id 挂进 kb 包 —— 细节见 SKILL.md「低频扩展」节与 runbook。

## 实现面(排障才读; SKILL 只留调用方判据)

- **取时与派生**: `kb.new issue` 经 timekit 单点取时(UTC+8 钉死, 与机器时区无关); 时间戳 / 命名 / 头部字段 / 封面徽标全由命令派生, 不手写。`kb.time` 只剩手写带日期文件时的用途。产出 `memory-bank/issues/<时间戳>-<类型>-<slug>.html` 并同步建独立 task(key=slug, issues=[自己], verify 占位, steps_provisional true); 不查同 topic, 目标已存在即 rc=1 不覆盖(issue 靠时间戳前缀天然区分)。
- **topic 与 task**: `doc-topic` 仅是 `commands run kb.nav` 台账的专题视图键, 不参与 task 合并; 同 topic 连建 N 条得 N 份 task, 缺该 meta 会静默漏掉视图(守卫 `.agents/skills/memory-bank/tests/test_docs_forms.py::test_issue_topics_present` 判红)。
- **状态派生**: 进度 `Open` / `In Progress` / `Done` 由绑定 task(默认 key=slug; 被 plan 收编后按 doc-refs 指到 plan task)的步骤与级联自动流转; `kb.status` 只用于非进度终态 `Dropped` / `Superseded` —— 两处(封面徽标 + `<meta name="issue-status">`)一起改、追加一行状态变更日志全由命令派生; 幂等(同状态翻转不抬时间戳), 词表校验单点 import(表外值直接拒绝)。
- **认领链两路**: 任务档案等可写件走 `kb.ref <件> --add <认领方>`; 计划/报告/存量切片属冻结件, `kb.ref` 拒写属预期 —— 由计划侧建件时的 `kb.new --refs` 反向补链, 或手工原位填其 `doc-refs` meta。
- **收尾机械面**: `kb.wrap` 按制品寻址给 task 追加事件 + checksum, 不建/不抬切片; 最近改动看 `kb.active`(零写入现算)。
- **分类取舍理由**: 类型 token 不加优先级 / 模块 —— 加了就又变成大单; 档位超时只写事实 + 待查, 入池是顺手记一笔而非先调查清楚。
