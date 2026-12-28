# 配置机制（排障 / 迁移才读）

> 索引在 [../README.md](../README.md)。**项目特有项一律外置**在 `<包>/.my-commit-flow.toml`：
> 红线文件 `red_lines`、高危文件 `warn_lines`、提交前闸门 `[[gates]]`、平台关键词 `platform_hints`、
> `staged_panic`。**缺这个文件就停手并引导生成**（不猜默认值 —— 猜错比停下来更贵）。

```bash
python <包>/scripts/_pipeline.py --init         # 按仓库特征生成初稿(confirmed = false)
# 打开逐项确认/修改: red_lines 必须手填; [[gates]] 看注释里的"判据"是否判对; 然后 confirmed = true
python <包>/scripts/_pipeline.py --show-config  # 看生效值与来源
python <包>/scripts/_pipeline.py --config <路径> # 临时用另一份配置
```

**初稿不是成品**：`--init` 只做两件安全的事 —— 红线**只给候选不代填**（靠猜的红线会漏掉最要命的那条），
闸门**多证据才下判断、判断不出就不猜**（猜错的闸门会让人以为该跑的跑过了）。判据写进注释便于核对。
预检会把「未确认 / 空红线 / 空 gates / 命令仍含 `<未填…>`」逐条报出来，防止照单全收
（空 `gates` 意味着提交前没有任何机检，零依赖仓库最容易踩）。平台关键词按识别出的技术栈给
（Python / Node / Make 各不相同），未识别则留空让人手写。

## 匹配语义：red_lines / warn_lines / gates[].match

三个清单的条目一律是 **fnmatch glob**（2026-11-17 S4 起，计划 26-11-17-0010 D9）：

- 对改动的**仓库相对整路径**匹配；**大小写敏感**（`fnmatchcase`，不随宿主 OS 归一）；`*` **跨 `/`**。
- **不带通配元的裸串 = 精确相等**。旧实现（前缀 `startswith` 或子串 `in` 双口径）已退役——
  迁移时按意图显式化：**前缀意图写 `foo*`，子串意图写 `*foo*`，精确相等写 `foo`**。

| 写法 | 命中 | 不命中 |
|---|---|---|
| `config.yml`（精确） | `config.yml` | `src/config.yml`、`xconfig.yml` |
| `src/*`（前缀） | `src/a.py`、`src/auto_qb/a.py`（`*` 跨 `/`） | `lib/src/a.py`、`srcx/a.py` |
| `*config.yml*`（子串） | `config.yml`、`src/config.yml`、`config.yml.bak` | `config-yml.txt` |
| `*.cookies*` | `a/b.cookies.txt`、`x.cookies` | 旧实现下这类写法**永不命中且无告警**（T4 面 A，已修） |

- glob 元字符 `?` / `[` / `]` 有特殊含义；字面量要转义（如文件名 `data[1].txt` 写
  `data[[]1[]].txt`）。
- `""`（空串）不是 glob——它是 `gates[].match` 的「每次提交都命中」哨兵，在
  `gates_for` 里于 glob 匹配**之前**短路（纯删除提交上闸门仍要跑，见 `_pipeline.gates_for`
  docstring），不要往 `red_lines` / `warn_lines` 里写空串。
- 同源面：`commit.py` 红线拦截面（`resolve_stage_plan`）、review 包 `_match_rule` /
  `sensitive_hit` 都走同一 fnmatch 口径——改语义要四处一起动（条目写法以本节为准）。

## 闸门字段：auto / timeout / each_limit

| 字段 | 默认 | 含义 |
|---|---|---|
| `auto` | `false` | `true` = 预检**真的执行**它（红了即 STOP）；`false` = 只打印给人 |
| `timeout` | `600` | 单条命令超时秒数；超时按失败计（不让卡死的命令挂住预检） |
| `each_limit` | `99` | `<each:>` 展开条数上限（顶层键；超了说明提交范围该拆） |

⚠ **这个 `timeout` 与 git 命令层的超时是两回事**：闸门 `timeout` 是**每条闸门命令**的上限（默认 600s，
配置项）；git 命令的**单次 20s + 重试 3 次**是流程内置的（不在这里配，可用环境变量
`COMMAND_FLOW_GIT_TIMEOUT` / `COMMAND_FLOW_GIT_ATTEMPTS` 覆盖）—— 见 `pipeline.md`「网络容错」节。

**未知键 / `timeout` 非法一律 STOP**（不是 WARN）：闸门可能很贵（全量测试 / 格式化 / 索引自洽），
一个拼错的键让它**静默失效**，比它直接报错坏得多 —— 报错会立刻被发现，静默失效会让人以为
"该跑的跑过了"，而且 WARN 会被淹没在十来行的检查表里。付的价钱：新增配置键必须先加进
`KEY_DEFAULTS` / `GATE_KEYS`，否则一写就挡住提交。

## 占位符（由预检展开，展开不了即 STOP，不降级成打印）

| 占位符 | 展开为 |
|---|---|
| `<root>` | 仓库根绝对路径 |
| `<skill-dir:NAME>` | skill 目录（`.agents/skills` → `.codebuddy/skills` → 用户级），**找不到即 STOP** |
| `<changed:GLOB>` | 本次改动里匹配的文件 → 拼成**一条**命令（排除已删除的） |
| `<each:GLOB>` | 按匹配文件把这条 `run` **复制成多条**命令，每条替换一个文件；条数上限 `each_limit` |
| `<each:GLOB\|--with-safety>` | 同上，但先拿 `<脚本> --safety` 探针问脚本本人，把「无参即真动作」的**摘掉**（摘掉数量会打印）；探针慢/挂住/非 0/没明说 `action-without-args` → 一律按不安全处理 |

自造占位符（如 `<改过的 py 文件>`）不会被猜 —— 残留的尖括号直接报 STOP。

### `--with-safety` 解决什么

冒烟闸门给脚本加的参数只有 `--help` 一种，而 `--help` **未必被脚本认**；脚本把陌生参数当"无参"
处理时，无参数 = 执行真动作，冒烟就变成**真跑一次动作**（`sync.py --help` 真的同步、`push.py --help`
真的推送）。所以这条闸门不用 `--help` 赌运气，而是先问脚本自己。

判据**按探针内容而非文件名规则**（文件名规则会在下次改名时静默失效）；新增"无参即真动作"的脚本
只需在它自己的 `--safety` 分支如实声明。完整判据与守阵见
`kb.pit show gate-probe-must-not-run-action-main-argv-none-parse-args-argv-or`。

## 运行期自动探测（换项目直接能用）

| 项 | 怎么探测 | 覆盖办法 |
|---|---|---|
| 仓库根 | 从脚本目录向上找 `.git`（目录或 worktree 的 `.git` 文件）；快照自举下副本在仓库外，改认 `COMMAND_FLOW_REPO_ROOT` 注入的真根 | — |
| 分支 | 跟当前分支 | 配 `branch` |
| 主线远端 | **`origin` 存在即主线**（2026-10-08 起主推 origin，镜像由 origin 主机决定）；无 origin 的仓库回退：候选名（`main_candidates`）里第一个 **URL 含 `main_host_mark`** 的（按 URL 特征而非名字），都不匹配则回退到候选里第一个存在的 | 无 origin 时配 `main_host_mark` / `main_candidates` |
| 镜像远端 | **由主线主机决定**：主机 ≠ 主线主机的第一个远端（origin 是 gitee 则镜像命中 github，反之亦然；**只配 origin 时没有镜像**）；按主机找不到再退回 `mirror_host_mark` / `mirror` 名字 | 一般不用配；旧键 `mirror_host_mark` 只在按主机找不到时兜底 |
| 禁用代理的 `-c` | 从 `git config` 读 per-URL 代理 key，没配就不加参数 | — |

上面这些只是**探测规则**，取值来源仍是外置配置 —— 也就是说：流程内置、项目事实外置，两边不混。

## 配置在流水线里什么时候被读

| 时机 | 读法 | 为什么 |
|---|---|---|
| `sync.py` / `push.py` / `commit.py` / `verify_ref.py` **启动** | `load_config()` | 进程开始时读一次，之后按这份快照跑到底 —— **一次调用 = 一个版本** |

**只有这一次**：入口脚本启动时先把整包复制到**仓库之外**的临时目录再从副本重入（快照自举，见
`pipeline.md`「快照自举」节），副本里的 `.my-commit-flow.toml` 就是这一次调用认的规则。中途 rebase 把
上游新版配置写进工作区**也不换规则** —— 那正是"同一次调用混两个版本"的来源。据此，
`_pipeline.reload_config` / `sync._reload_cfg`（以及同源的 `refresh_package_modules`）已**退役**：
它们只能在选定的几个点上打补丁，覆盖不全（入口脚本自身无法热刷新、配置重取只覆盖两个点）。
若上游改动了本包，`ship.commit` 会登记一行 `快照: 上游改动了本包 → 本次仍按启动版本运行, 重跑以采用新版本`
（不静默）。判据与守阵见 `kb.pit show self-rewrite-config`；快照机制的守阵是
`scripts/test_snapshot.py`。

## 2b 去项目化：外置键与同步钩子（缺省关闭）

包内代码**不内置**任何项目路径或项目脚本调用；以下键全由各仓库实例在 `.my-commit-flow.toml` 回填原值。
`--show-config` 默认只打印 2b 前的 18 个核心键（输出契约逐字不变）；`--show-config --extended`
才打印全部生效键（含 `[[hooks]]`）。展示白名单不参与生效值合并 —— 隐藏 ≠ 关闭。

| 键 | 默认 | 含义 |
|---|---|---|
| `full_gate_task` | `""` | 提交闸门里「全量测试」的任务名；空 = 不落基线切片 |
| `baseline_dir` / `baseline_template` / `report_rel` | `""` | 切片落盘目录 / 模板 / 闸门报告路径（仓库相对） |
| `bookkeeping_prefixes` | `[]` | 评审边界记账前缀（跨仓通用的 `.review-cache/` 恒豁免） |
| `selection_map_rel` / `selection_map_collector` | `""` | rebase 撞车裁决的映射路径与纯函数采集器脚本 |
| `changed_extra_paths` | `[]` | 合流复跑 `<changed:>` 扩面路径（git pathspec 列表） |
| `coverage_required` | `true` | F-07：覆盖率字段是否必填；`false` 时 `statements=0` 可通过 |
| `coverage_label` | `"statements"` | F-07：覆盖率口径标签 |
| `auto_resolve_generated` / `generated_*_cmd` | `false` / `""` | 生成物自动化解，2b 起缺省关闭且不再内置项目生成器路径 |
| `baseline_keep_recent` | `1` | 默认值不动；F-08 只加「裁剪前打印将删清单」 |
| `hooks` | `[]` | 同步钩子声明表数组，缺省无 |

`[[hooks]]` 字段：`stage`（`pre` = fetch 前 / `post` = 同步主体成功后）、`when`
（`always` / `git_config:<key>` / `path_exists:<path>`）、`command`（支持 `<python>` / `<root>` /
`<script>` / `<skill-dir:NAME>` / `<backup-ok>`）、`script`（仓库相对，用于 F-17 指纹守卫）、
`note` / `role`、`timeout`、`silent`。未知键 / 非法值一律 STOP。
**F-17 守卫**：若 `script` 被本次同步（fetch + 快进 / rebase）改写，跳过该钩子并打印
`[hook] 跳过 <note>: 脚本被本次同步改动`；非 `silent` 钩子返回非零时同步出红结论行并打印钩子输出
（不吞）。`silent = true` 沿用旧「静默跳过」语义，隔离历史静默钩子的输出契约。
