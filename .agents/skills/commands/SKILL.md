---
name: commands
description: '项目命令统一入口:跑测试(pytest)/格式化/提交推送(git commit/push)/依赖同步(uv)等先来这里找 task id,裸跑会丢包内环境陷阱。命令单点定义在 <仓库根>/.commands/*/config.toml 与 .agents/skills/*/commands.toml,只认 task id。USE FOR: 想跑项目命令(先 list)或加新命令(add 收录协议)、用户说"跑测试"/"提交"时。DO NOT USE FOR: 一次性调试、"该不该做" —— 只管怎么跑。'
user-invocable: true
---

# commands

项目命令的统一调用面:要跑命令时不去文档里抄,先 `list` 定位再调。

## 核心原则

- **先 task id, 后裸命令**: pytest / yapf / git commit / 依赖同步 / 包内脚本, 第一步找 task id; 裸跑会丢包里单点的环境陷阱(TMPDIR / cmd.exe 写法 / 红线拦截); 一次性调试直接跑。
- **命令只在项目根跑**: 先 cd 过去, 再 `commands run <task>`; cwd 不在根见 wrapper.md。

## 怎么调用

写法一律 `commands run <task>`(文档与回复同此写法); 子包两种都认(`ship.commit` / `包/子包.<task>`)。

| 子命令                  | 作用                                     |
| --------------------- | -------------------------------------- |
| `run <task>`          | 校验前置后执行,超时按失败计; **常规路径只用它**          |
| `list [包路径] [--all]` | 列出可用 task 与「何时用」; `--all` 或给包路径展开全部    |
| `show <task>`         | 打印展开命令与 `doc` 指针,不执行(排障/自证)           |
| `usage [--days N] [--by-repo]` | 只读汇总近 N 天 human 调用的 Top N 与零调用清单,给命令升降级/瘦身做依据 |
| `add`                 | 收录新命令进包(默认 dry-run)                     |

首次 `commands run <task>` **直接试跑**, 报 command not found 才按 [wrapper.md](references/wrapper.md) 装一次(幂等); 安装本体见该文。引擎现在为每次 `run` 静默记一条本地流水(成败/耗时/仓库哈希/source), 写失败不影响 run; `usage` 默认只数 human。

## 调用纪律

- **STOP(rc=1)**: 配置写错 / 占位符展不开 / 参数给了不接参的 task / `requires` 前置非 0 —— **不静默降级**, 静默失效比报错坏得多。
- **命令非 0(rc=1)**: 失败输出自带「原因 + 下一步」—— 语义在那, 不在 rc 数字; 不要盲目照着重跑。
- **别抄命令**(含照抄命令本体)—— 可能正是"看着正常但不生效"的那版, 反漂移闸门也判红; 用 `list`/`show` 取。
- **别裸跑**已收录命令的等价物(见上面「先 task id」)。

## 收录协议

**先问能不能并进已有的族命令**(同一脚本的子命令 → `commands run <族> -- <子命令>`, 不新增 id); 并不进去才看三条判据,**任一命中**才收: ①**重复**(本会话第二次) ②**难拼**(≥2 个环境前缀/参数) ③**易错**(有"看着正常但不生效"的写法); 都不中**不收**。

细节(先并后新 / 层级 / add 用法 / 写法 / 引擎只认包 / 守卫)见 [howto-add-command.md](references/howto-add-command.md), 收录时才读。
