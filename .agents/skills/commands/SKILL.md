---
name: commands
description: '项目命令的统一入口:想跑测试(pytest)/格式化(yapf)/提交推送(git commit/push)/依赖同步(uv)/建索引这类项目命令,先来这里找 task id —— 裸跑等价物会丢包内环境陷阱。命令单点定义在 <仓库根>/.commands/ 的包里,只认 task id。USE FOR: 想跑任何项目命令时(多半已收录,先 list);已知 id 直接 run;想加新命令先 list 查重再走 add 收录协议;用户说"跑一下测试"/"提交"时。DO NOT USE FOR: 一次性调试命令(直接在对话里跑)、"该不该做这件事" —— 只管"怎么跑",不管"该不该跑"。'
user-invocable: true
---

# commands

项目命令的统一调用面:要跑命令时不去文档里抄,先 `list` 定位再调。

**缺省规则 —— 先 task id, 后裸命令**: pytest / yapf / git commit / 依赖同步 / 包内脚本, 第一步找 task id; 裸跑会丢包里单点的环境陷阱(TMPDIR / cmd.exe 写法 / 红线拦截); 一次性调试直接跑。

**迭代期纪律(计划 26-12-01-0327 D3/D4/D9)**: 改完代码先 `commands run test.fix -- <args>` 红转绿、绿了再提交 —— `--lf` 只重跑上次失败集(无历史失败回落全量, 绝不写 `--lfnf=none` 以免 0 用例假绿), 形态是手动按需(`test.one` + `--lf`), 不引入 watch; `--no-cov` 避开覆盖率假红。**这是迭代反馈, 不替代提交闸门**: 绿了之后提交仍走 test.quick 全量 / my-commit-flow 闸门按指纹复用判定, `test.fix` 不是闸门。这条纪律只落在 commands SKILL.md, **AGENTS.md 一字不动**(8000 字符预算)。

> `<skill-dir>` = 本 skill 目录(先 Glob 定位 `**/commands/scripts/run.py`); 命令只在项目根跑: 先 cd 过去, 再 `commands run <task>`; cwd 不在根见 wrapper.md。

引擎只认识包:项目事实全在 `<包>/config.toml` —— 加命令只有"放进某个包"这一条路,包外文件引擎扫不到(静默失效)。

## 入口:先试跑, 失败才装

`commands run <task>` **直接试跑**; command not found 才装一次(幂等):
`python <skill-dir:commands>/scripts/install_wrapper.py`(仓库根 + PATH, 跨项目共享)。
坑见 [references/wrapper.md](references/wrapper.md)。

## 记法

- **文档记法** `commands run <task>` —— 文档与回复一律用它; 子包两种写法都认(`ship.commit` / `包/子包.<task>`)。
- **真实入口** 装 wrapper 即它本身; 没装时展开 `python <skill-dir:commands>/scripts/run.py <子命令> [参数]`。

## 四个子命令

| 子命令 | 作用 |
|---|---|
| `run <task>` | 校验前置后执行,超时按失败计。**常规路径只用它** |
| `list [包路径] [--all]` | 默认一级(`tier = 1`)带「何时用」, 二级(`tier = 2`)折成每包一行索引; `--all` 或给包路径全展开 |
| `show <task>` | 打印展开命令与 `doc` 深读指针,不执行(排障/自证) |
| `add` | 收录命令进包(默认 dry-run) |

`run` 输出**全文透传, 引擎不做有损摘要**;`requires`/`risky` 任务先自证**首条**命令(共 N 条, 全量 `show`)再跑。
「有损摘要 + 略过 N 行提示」是反模式: 会逼出 show → 裸跑两步返工, 比列表变长更贵。协议行 `RESULT/WHY/NEXT/EVIDENCE:` 失败时紧跟 `[FAIL]` 转述(正文剥掉不重复); **文本无裸 rc**。
省 token 走**声明式静默**: 任务在包配置标 `silent_success = true`(test.full/quick/pkg) → 成功只出结论行(`N passed`/`TOTAL`), 失败照旧全文; 要明细: `show` 取命令自跑。内部命令「能静默尽量静默」靠这条旗标, 不靠引擎截断。

## 引导:分级, 少下钻

- **定位** → `list`: 全部 id 一次看全, 不必下钻; 已知 id `run`(二级照常); 细节 `show` 的 `doc` 指针。

包内 README 与 `references/` 是**包私有**(引擎不读):按 `doc` 指针按需读,**不要整读**。

`*` = 高频命令记号(pin), 只给一级; 二级带 pin 引擎停手。

## 收录协议

**先问能不能并进已有的族命令**(同一脚本的子命令 → `commands run <族> -- <子命令>`, 不新增 id); 并不进去才看三条判据,**任一命中**才收: ①**重复**(本会话第二次) ②**难拼**(≥2 个环境前缀/参数) ③**易错**(有"看着正常但不生效"的写法); 都不中**不收**。

`add` **默认收二级**(升一级要 `--tier 1`, "何时用"不超过 80 字符), 每次输出**收录五问**。细则(先并后新 / 层级 / 写法 / 守卫)见 [howto-add-command.md](references/howto-add-command.md),收录时才读。

## 停手点

- **STOP(rc=1)**:配置写错 / 占位符展不开 / 参数给了不接参的 task / `requires` 前置非 0 / task id 重复 / 包名≠目录名 / `doc` 指针落空 —— **不静默降级**, 静默失效比报错坏得多。
- **命令非 0(rc=1)**:失败输出自带「原因 + 下一步」—— 语义在那, 不在 rc 数字; 不要盲目照着重跑。

## 反模式

- 抄命令(含照抄命令本体)—— 可能正是"看着正常但不生效"的那版, 反漂移闸门也判红; 用 `list`/`show` 取。
- 裸跑已收录命令的等价物(见顶部缺省规则)。
- 见命令就收 —— 三条判据同时是上限,否则配置变垃圾桶。
