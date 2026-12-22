# 怎么跑测试

> 摘要: 跑全量的完整命令、内置的 `TMPDIR`、耗时口径、WSL 侧复现与并行默认这类环境纪律, 以及全量轮与提交闸门共用凭据的复用口径。
> 触发: 跑测试, 全量, pytest, uv sync, TMPDIR, 覆盖率, 耗时, 并发, WSL, 图形化配置编辑器, 沙箱, 超时, 守护进程, 转发, host, 作业, 凭据复用, gate-reuse, no-gate-reuse

## 命令

四个合法触发(唯一判定表; 其余写法都不合法):

| 触发 | 命令 | 口径 |
|---|---|---|
| 提交闸门 / 收尾默认 | `commands run test.full [-- --select \| --no-select \| --force \| --no-gate-reuse]` | 两态化(26-12-22-0138): selective(`--no-cov`, 不落切片)或 full(判闸、落切片、自动采集并前移 base); 无 `--reason` 必填; 全量轮与闸门共用凭据(同树复用, 见下节), 基线切片由提交链自动生成(选择化轮 / 复用轮不落) |
| 迭代失败回路 | `commands run test.fix -- <上次失败用例>` | 改完先重跑失败用例, 绿了再提交 |
| 单文件 / `-k` 排查 | `commands run test.one -- tests/unit/xxx.py` 或 `... -- -k <kw>` | 内置 `--no-cov` |
| 性能基准 | `commands run test.perf` | 无插桩环境跑 A4 + kb 索引 2s; full/CI 插桩面数字失真 |

### 测试选择两态与全自动采集(26-12-22-0138 D1/D2/D4/D8)

选择只在 run 行传 `--select` 时开启(裸跑 / 裸 pytest 永不选择):

- `--select`: 开启选择。`test.full` 由选择器判两态:
  - `selective`: 按变更窗口缩成文件清单, 追加 `--no-cov`, 响亮声明; **不判覆盖率闸、不当基线、不落基线切片**(也不触发裁剪)。
  - `full`(**已并入 collect, full ⊇ collect**): 跑整个 `tests` + 覆盖率闸 + 落基线切片, 追加 `--cov-context=test`, pytest 成功后**自动调采集器**刷新 `memory-bank/testing/test-selection-map.json`、前移 `base_commit` 到本轮 HEAD、窗口归零 —— 无需手敲 collector。触发: fail-closed(映射损坏/缺失、base 无效、lastfailed 损坏、共享测试设施改动)、选择率退化(>60%, 7 天时钟兜底)、`--force`。
- `--no-select`: 关选择, 强制全量(poka-yoke, 纯全量不采集)。
- `--force`: 绕过选择走全量(兜底之一); 可与 `--select` 同传。

**采集闭环失败语义(D5)**: pytest 成功但采集器失败 → 整轮判失败(`rc≠0`)、不写映射、`base_commit` 不前移, 下一轮 full 自愈; 采集器只写文件、不碰 git, 映射作回写件随正常提交入库。工作树里该 map 的改动是 full 轮自动采集产物(顶层 `_guidance` 与结束输出行写明来源), **不要手工编辑或回退**, 不纳入评审面。提交链只读报告的 `drop_baseline_slice` 决定是否落切片(`mode` 仅供查看), 旧报告无字段按全量轮处理。

### 命令层凭据复用(issue 26-12-21-0427)

缓存属于**命令本身**: `test.full` 的**全量 / 采集轮**由命令自己按 `command_id=test.full` + 声明面指纹读写 `.git/gate-reuse-cache.json`(TTL 3h, fail-closed)。手动 `commands run test.full` 与 ship.gate 同名闸门跑的是同一条命令, 因此天然共用凭据 —— 一侧真跑绿后另一侧同树直接复用(秒级返回)。调度层(my-commit-flow)只负责执行与透传 `--no-gate-reuse` 旗标(`AUTOQB_NO_GATE_REUSE=1`), 不判复用也不记账; 算法单点在 `scripts/command_cache.py`。

**不参与缓存**: 选择化轮、带 `-k` / `-m` / 测试文件等透传 pytest 参数的窄化轮、跑红、指纹算不出 / 缓存损坏。绿凭据的写入还要求判定时与跑后树一致; 不一致只真跑不记账。复用轮保留上一轮报告数字并写 `reused=True` 信号, 提交链据此不落切片(旧报告无该字段按真跑处理)。

反例清单:

- 不要每次改完代码都跑 `test.full` (迭代定向用 test.one / test.fix)
- 不要裸 `uv run pytest <单文件>` 不带 `--no-cov`
- 不要把 perf 塞回 full/CI (插桩计时失真)
- 不要手建基线切片或手抄测试数字 (提交链自动生成)
- 不要手工编辑/回退自动采集的 `test-selection-map.json` (随正常提交入库)

```bash
commands run env.sync                              # 依赖统一 uv 管理 (pyproject.toml + uv.lock); 首次 / 依赖变更后
commands run test.full                             # 提交闸门 / 收尾默认: 两态化自动采集, 无 --reason 必填
commands run test.full -- --select                 # 选择化子集跑或自动采集全量
commands run test.full -- --no-select              # 显式全量, 纯全量不采集
commands run test.full -- --force                  # 强制全量, 落切片+自动采集
commands run test.full -- --no-gate-reuse          # 跳过凭据复用, 强制真跑(仍写新凭据)
commands run test.fix -- <上次失败用例>             # 迭代失败回路: 改完先重跑失败用例, 绿了再提交
commands run test.one -- tests/unit/xxx.py          # 单文件 / -k 排查: 内置 --no-cov
commands run test.one -- -k <kw>                    # 同上, 按关键词
commands run test.perf                             # 性能基准: 无插桩环境跑 A4 + kb 索引 2s
```

- **当前基线数字** → [baseline.md](baseline.md)(口径段; 看数字 `commands run kb.baseline`); **逐次增量流水** → `testing/baselines/` 切片。
- `pyproject [tool.pytest.ini_options]`: `pythonpath = src`(env.sync 也会把项目 editable 装入 venv, 双保险), `testpaths = tests`, addopts 含覆盖率。
- **覆盖率闸只归全量, 且分平台**: 阈值**不在 `pyproject [tool.pytest.ini_options]` addopts**, 单点在 `tests/unit/_covgate.py` 的 `COVERAGE_FLOOR_WIN` / `COVERAGE_FLOOR_OTHER`(当前 Windows 99.2 / 其它平台 98.5, 2026-12-06 临时降档, 见 issue 26-12-06-0925-test-coverage-debt-99-26; 补测后抬回 99.5 / 99.0); `tests/unit/conftest.py::pytest_configure` 只负责转调 `_covgate.apply`, 真正的启动期接线在 `tests/conftest.py`。它是对**全量收集面**设的门槛。`test.one`(单文件/筛选)已**内置 `--no-cov`** —— 部分运行收集面小, 覆盖率必然远低于门槛, 不关闸就会把「用例全绿」打成覆盖率 FAIL(假红); 裸跑 `uv run pytest tests/unit/x.py -q` 仍会撞这条(需手工 `--no-cov`)。判据与处置见 `kb.pit show single-file-coverage-gate`, 分平台阈值为何必需见 `kb.pit show coverage-floor-platform`。

## ⚠️ 测试命令走宿主转发守护进程, 日常不再要求手工关沙箱

标 `host = true` 的命令(名单在各 `.commands/*/config.toml`)由本机常驻**宿主转发守护进程**执行: 客户端只排队、跟随、轮询; 作业在提权 High IL 上下文(`token_elevation=1`)里跑, 不过工具 shell 沙箱; 旧口径「沙箱里全量跑不完」不再是日常约束。

- **默认跟随到终态**: 标 `host = true` 的命令默认(交互与非交互一律)跟随作业输出直到终态, 直接回原命令结论行——不再按 TTY 分流、不再默认等时间块后回 `running job` 回执。只有显式 `--host-wait <秒>` 才改回等一个时间块、`--detach` 才提交后立即返回; 这两种未完时回 `running job=<id> elapsed=…` 并附一行「作业仍在运行, 这不是命令结果; 用 `commands run host.job -- log <id>` 取结论」, 别把回执当结果。`AUTOQB_HOST_WAIT=<秒>` 只调等待块时长、不单独切换模式(只设它仍走跟随)。作业内命令默认静默, 只在最后一屏给结论, 中途输出主动拉日志。
- **排障**: `host.status` → `host.queue` → `host.job -- list|log <job>|cancel` → `host.session -- ensure|list|end`。
- **fail-closed, 不静默回退本地**: 未装/离线不降级沙箱直跑; 计划任务被 `/End` 后客户端自动 `schtasks /run` 拉起一次再试, 仍失败明确报错并附安装指引。装机一次 `commands run host.install`(只弹一次 UAC), 安装根 `%LOCALAPPDATA%\commands-host`(`runtime/jobs/logs/sessions/registry.json`)。
- **未标 host 的命令仍本地直跑**: 轻命令与不转发的长前台任务(`test.linux-e2e`、`dev.run`、`dev.sim`)留在工具 shell 本地执行。
- **应急: 守护进程不可用时的手工提权**。历史实测(2026-12-12)判据留作应急依据: 沙箱把 pytest 文件 IO 拖慢数倍以上, `test.full` 沙箱内三轮超 1800s 上限且报告产物不落地, 非沙箱同代码数分钟量级全绿(数字看 `kb.baseline`, 不抄)。守护进程挂掉需人工排查时, 应急路径仍是**非沙箱/提权 shell** 跑 `test.full`(可借 `.review-cache/run_ship_elevated.cmd` 这套 runas 包装, 仅应急); 长时间无输出/产物不落地/CPU 很低即按沙箱/环境处理。
- **关沙箱(应急面)**: 子进程无法自判沙箱, 不做代码级拦截; 关沙箱 = agent 侧 shell 显式关闭, 或用户侧 Settings → Permission Approval(`%USERPROFILE%\.trae-cn\permission\global.json`)关掉该工作区 shell 沙箱。
- **同族坑**: 沙箱假红判据与复发史见 `kb.pit show sandbox-full-run`; 守护进程装机/换机/作业环境三类坑见 `kb.pit show host-forward-daemon`。

## ⚠️ `TMPDIR` 由 pytest 进程内自举探测 —— 不要再手工加前缀

- **历史**: 工具 shell 的 `TMPDIR` 曾默认指向 `H:\Temp`, pytest 会在**会话结束的清理阶段**抛
  `PermissionError`(**测试本身是过的**)⇒ **退出码非 0**、提交闸门误判红; 改 H 盘权限 / 只改 `TMP` / `TEMP` /
  只加 `--basetemp` 均**无效**(Python 的 `tempfile` **先读 `TMPDIR`**)。
- **现在**: 前缀写法**已废止**(2026-11-02, 计划 26-11-02-0657) —— `TMPDIR` 不再由命令前缀设置, 改由
  `tests/unit/_tmp_bootstrap.py` 在 pytest 进程内自举探测(单一配置点 `TMP_ROOT_CANDIDATES`, R→H→系统 temp,
  实例根固定为 `<base>/<hash8>/`); 外部 TMPDIR 不含自举标记 → `[WARN]` 响亮警告后忽略其值、由自举接管
  (不再 rc=4), 调用者**看不见也不用管**。
- ⚠ 手工加 POSIX 前缀 `TMPDIR=… cmd` 在本 shell **不生效**(实测 rc=1), 别再这么写。
- 完整判据与"治本解"见 `kb.pit show tmpdir`。

## 环境纪律

- **并行是默认**(`pyproject [tool.pytest.ini_options]` 的 `addopts = -n 8 --dist=worksteal`, 需 dev 依赖 `pytest-xdist`;
  上调依据 / sidefx 台账回传 / 覆盖率 partial 与串行差 1 的样本与判据见 `kb.pit show parallel-run-n-0-my-commit-flow-2026-10-03`;
  `--dist=worksteal` 定案见 issue 26-12-21-0427 —— 默认 `load` 在慢 worker 上不再补货、也不窃取, 慢文件占住一个 worker 形成长尾):
  **单文件排查用 `-n 0`** —— 并行会慢在 worker 启动上。
  ⚠ 既有说法"`FakeQbServer` 绑固定端口所以不能并行"**事实有误**(它用 `("127.0.0.1", 0)`)。
- 测试**基本全部使用 Fake, 不连真实 qBittorrent**(随时可全量运行)。唯一例外是
  `test_local_qb_service.py` 与 `test_ui.py::test_connect_failure_throttles_logging`(走 `FakeQbServer`)。
- **耗时画像**: **当前数字以 [baseline.md](baseline.md) 为准, 本节只记口径**(避免两处各自漂移)。
  ⚠ **单次数字没有意义, 报耗时必须带区间** —— 逐次实测集只在 [baseline.md](baseline.md) 里枚举一处。
  ❗耗时曾由"每次文件操作的固定开销"支配(不是 Python / 覆盖率), **已由系统层排除项治好** ——
  若哪天又变慢, **先按操作类型逐项复测**, 并注意白名单**粒度**(只加项目子目录没用, 要按 Temp 目录加)。
  成因定位三步与探针见 `kb.pit show perf-measurement-61d292d922`。
- ⚠ **别用 `| tail -N` 接 pytest** —— 会缓冲到进程结束才出输出, 容易误判成卡死。
- ⚠ **别用"全量总时"判断某处优化省了多少** —— 会被别处抵消(实测: 守卫收尾从 4.7~9.0s 掉到 1.04s,
  总时却没降, 因为同一次跑里另一处冒出 10s)。收益一律看 `--durations` 里**目标条目本身**或 A/B 两次跑。
- ⚠ **有并发负载时测出的耗时一律是假的**(本机放大得特别狠: 同一份代码 62.87s ↔ 124.48s)。
- ⚠ 主循环节拍类用例用**真实睡眠**(0.05~0.6s)观测节拍, **不能用 mocked 时钟** ——
  时间不前进会导致"两条线都不到期"的死循环, 用例会**挂死而非失败**。
- 总覆盖率**以 [baseline.md](baseline.md) 为准**(此处不抄数字)。

## WSL 侧复现(平台差异)

- **不要复用 Windows 建的 `.venv`**: 项目在 `/mnt/d/...`、`.venv` 是 Windows 侧 `commands run env.sync`
  建的(`Lib/` + `Scripts/`)时, WSL 的 uv 会判定环境不兼容并试图删掉重建 ⇒
  `error: failed to remove directory .venv/Lib: Input/output error (os error 5)`,
  而且可能把 Windows 侧的 venv 弄坏。
- **解法**: 给 WSL **单独指定环境目录** —— 先 `export UV_PROJECT_ENVIRONMENT=/tmp/aqb-venv`,
  再 `commands run env.sync` 与 `commands run test.full`
  (首次同步约几十秒, 之后 `/tmp` 里的环境可复用)。
- ⚠ **仓库副本要 `cp -r` 到 `~/` 下**(不要放 `/tmp`): 副本落在临时目录里会让 `test_sidefx.py` 的两条
  `is_temp_path` 类用例**假红**(实测 /tmp 副本 2 failed, 同代码挪到 `~/` 即 0 failed —— **不是回归**)。

## 客户机形态: 无本地 docker 引擎, testbed 走远程宿主机 (2026-11-28)

> 已外迁: 客户机形态整节(拓扑 / `ensure_docker` 就绪单点 / 宿主机三件套配置 / 验证 / 诊断口径 / TMPDIR 实例根实证) → [attachments/run-remote-docker-testbed.md](attachments/run-remote-docker-testbed.md)(2026-12-20 cap 清零); 配方与自动回落机制仍以本主题为单点。

## 图形化配置编辑器测试

- `test_config_schema.py` —— UI 元数据与配置键 / 插件的**一致性守卫**: 顶层键 vs `KNOWN_CONFIG_KEYS`、
  各段子键 vs `KNOWN_*_KEYS`、插件表 vs `registry`、kind / optional / enum 形态自检。
- `test_config_writer_*.py` —— 结构化写回: 读取语义 / 校验拒绝不碰磁盘 / 注释与标量风格保留 / 增删键 /
  R 级回退 / 预览不落盘 / 有损数字串不被规范化。
- ❗**新增配置键或插件时必须同步 `config/schema.py`**, 否则守卫测试**直接失败**。
