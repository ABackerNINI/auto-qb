# PORTING — commands(自制: 命令引擎)

轨道移植 runbook 单点: [memory-bank/references/PORTING.md](../../memory-bank/references/PORTING.md) —— 双场景详版/配置落点/回落语义一律以它为准, 本件不复制, 只声明本 skill 的依赖面(照实核实)。

| 依赖面 | 内容 |
|---|---|
| 数据件 | 无 —— 引擎零数据件; 实际命令来自 `.commands/*/config.toml` 与 `.agents/skills/*/commands.toml` 注册的包, 不拷包 = `commands list` 空转 |
| 配置键 | 引擎无自有配置, 唯一读上述两处命令注册(schema 三块, 键白名单单点 `scripts/_config.py`); `.commands/` 下 `[pack].name` 必等于目录名, 内嵌 skill 的 `[pack].name` 全树唯一即可(可异于目录名); `<pack-dir>` 展开到本包目录, `<skill-dir:NAME>` 占位符项目级 `.agents/skills/` 优先、用户级兜底 |
| 可选守卫 | 无 |
| 其它 | 解释器取 `<python>` = 当前解释器 `sys.executable`, 零配置零探测; 引擎由 wrapper 经 `uv run` 启动、环境已同步(R-7 差异见 memory-bank runbook「第三方依赖与钉版」) |

## 需要哪些别的单元 (单拷即可复现)

- **通用单元**: 无 —— 引擎零领域零项目事实, 不 import 任何单元代码; 自带测试全绿。
- **项目侧工具(不随本单元移植)**: `.commands/*/config.toml` 与 `.agents/skills/*/commands.toml` 的包注册、目标项目解释器与环境同步、host 宿主转发包(Windows 实机可选); 通用 runner 契约由目标项目按 `[runners."host"]` 自定。
- **F-05**: 通用代码里的 `kb.pit show <id>` 是源仓出处指针, 移植后仅作出处。
- **F-21**: Node 契约由目标项目自定。

- **新项目绿地**: 拷本 skill + 按模板建包, 走 runbook 移植单位清单表 #2/#3。
- **开发中途存量(重点)**: 引擎零配置直接拷, 包按需逐个收编 —— 项目已有脚本先照旧跑, 收编一条录一条 task id(口径见 runbook 双场景 B)。

## 宿主转发守护进程(已内置)

标了 `runner = "host"` 的任务由引擎以子进程调用 `[runners."host"]` 声明的包入口脚本(透传 argv/stdin/stdout/返回码), 该入口再把请求经命名管道(默认 `\\.\pipe\commands-host-<用户名>`)发给本机常驻守护进程, 作业在提权 High IL 上下文(`token_elevation=1`)里用该 clone 自己的 `commands.cmd` 跑命令; 客户端只排队、等块、轮询。引擎不 import 宿主代码、不改 `sys.path`。移植到新机器/新 clone 不需要搬守护进程代码, 但**机器级安装要做一次**。

### 装一次

- `commands run host.install`: 复制运行时到安装根并注册最高权限计划任务 `CommandsHostForward`(登录自启、崩溃重启), 首次触发一次 UAC; 重复安装幂等, 升级按版本校验后替换运行时。
- 安装根缺省 `%LOCALAPPDATA%\commands-host`(`runtime/` 运行时代码、`jobs/` 作业记录、`logs/` 作业日志、`sessions/` 会话注册表 `registry.json`; 可用 `COMMANDS_HOST_INSTALL_DIR` 覆盖, 测试用)。
- 卸载: `commands run host.uninstall`(默认保留数据目录, `--purge-data` 才清理)。

### 标记语义与名单

- `runner = "host"` 是任务级声明(写在各包 `config.toml` 的 `[tasks.*]`), 引擎据 `[runners."host"]` 调度子进程; 守护进程不维护名单、不复核标记。
- 本仓现有 14 条: 测试 9 条 `test.full` / `test.perf` / `test.commands` / `test.one` / `test.fix` / `test.random-order` / `test.linux` / `test.linux-env` / `test.linux-clean`; dev e2e 3 条 `dev.e2e` / `dev.e2e-fast-shard` / `dev.e2e-perf-serial`; `env.sync` / `ship.commit`。
- 已删的 `test.quick` / `test.pkg` / `test.pkg.scoped` 不再在此名单; 具体名单以各包 `runner` 声明为准。
- 刻意不标: `test.linux-e2e`(任务 timeout 11400s > 守护进程硬顶 `job_max_seconds=7200`)、`dev.run` / `dev.sim`(前台长跑, Ctrl-C 只断轮询、不取消作业)。轻命令留本地直跑。

### 默认跟随与排障

- 默认跟随到终态: 标 `host = true` 的命令默认(交互与非交互一律)跟随作业输出直到终态, 直接回原命令结论行, 不按 TTY 分流、不默认等时间块。只有显式 `--host-wait <秒>` 才等一个时间块(默认 240s)、`--detach` 才提交后立即返回; 这两种未完时回 `running job=<id> elapsed=…` 并附一行「作业仍在运行, 这不是命令结果; 用 `commands run host.job -- log <id>` 取结论」, 别把回执当结果。环境变量 `COMMANDS_RUNNER_WAIT=<秒>` 只调等待块的时长、不单独切换模式(只设它仍走跟随; 键名刻意不带 `COMMANDS_HOST_` 前缀以免命中作业标记递归拒绝)。作业内命令默认静默, 只在最后一屏给结论。
- 排障套路: `host.status`(安装/管道/版本/队列/会话) → `host.queue`(排队与活动作业) → `host.job -- list|log <job>|cancel` → `host.session -- ensure|list|end`。
- 失效模式是 **fail-closed**: 未装/离线不静默回退本地直跑; 计划任务被 `/End` 后客户端自动 `schtasks /run` 拉起一次再试, 仍失败明确报错并附安装指引。作业内递归请求被拒(`recursion_blocked`), 跨根请求被拒(`cwd_outside_session`)。

### 旧提权包装的定位: 应急手段

`.review-cache/run_ship_elevated.cmd` 是早期手写的 runas 提权包装: 内 `UV_FROZEN=1`、前置 uv/Git bin、`cd /d` 仓库根、`call commands.cmd run ship.commit` 落日志与 done 标记, 由 `Start-Process -Verb RunAs` 拉起。日常已由守护进程作业承担, **只有守护进程不可用、需要手工提权排查时**才手工用它; 它是 gitignore 的本地脚本, 不入库、不随移植带走。
