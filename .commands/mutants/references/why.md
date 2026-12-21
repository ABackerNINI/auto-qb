# mutants 包 —— 为什么这么写 / 排障

> 包私有深读(引擎不读它, 只在 `commands show mutants.step` 的 `doc` 指针里出现)。**排障才读, 别整读。**
> 方法论文档在 skill [mutation-testing](../../../.agents/skills/mutation-testing/SKILL.md); 实测证据在报告
> [26-10-08-0231](../../../memory-bank/reports/26-10-08-0231-report-mutation-testing-feasibility.html)。

## 为什么要有脚本(而不是四条 `run` 串)

一轮 mutmut 是六步: **刷新镜像 → venv 就绪 → 装工具 → 清缓存 → 写 `[tool.mutmut]` → 跑 → 取结果**。
(venv 就绪一段: WSL 时代 = `uv sync`; **现役容器 = cp -a 模板 venv + uv export --no-hashes + uv pip install delta**, 见下节框注。)
每一步都有「看着正常但不生效」的写法(镜像路径的 `~`、`uv run` 会 prune 掉 `uv pip install` 的工具、
旧 `mutants/` 缓存让 mutmut 提前收工、deselect 表随测试拆分漂移…)。写进 `config.toml` 的 `run` 串
要么拼不出来, 要么拼出来但静默跑错。收进脚本后, **改配置比改记忆可靠**。

## 已验证的命令(2026-10-08 实测, WSL 时代历史留痕)

> ⚠ **历史(WSL 形态)——2026-11-12 S4 起 mutants.step 六步后端 = `docker exec auto-qb-testbed bash -c`**
> (计划 26-11-12-0152), venv 路线 = **cp -a 模板 venv + uv export --no-hashes + uv pip install delta**,
> **不用 uv sync**(R4 机制事实: `uv sync --frozen` 按 uv.lock 的 files.pythonhosted.org 绝对 URL 下载,
> 镜像索引对它无效)。**现役单点 = `.commands/mutants/config.toml` 的 setup/run note 与
> `scripts/mutants.py` 头注**; 本节命令按 WSL 时代原文留痕, **别照抄**。

```text
# mutmut(WSL, 主力) —— mutants.step -- run 展开成这几步(WSL 时代; 现役见上方框注)
git -C <mirror> fetch -q origin develop && git -C <mirror> checkout -q -f -B develop FETCH_HEAD
cd <mirror> && uv sync -q
cd <mirror> && test -x .venv/bin/mutmut || uv pip install -q mutmut==3.8.0
cd <mirror> && rm -rf mutants mutmut-cache.db
cd <mirror> && .venv/bin/python .commands/mutants/scripts/set_conf.py --target '<glob>' --timeout-multiplier 15 --pool <files...>
cd <mirror> && .venv/bin/mutmut run --max-children 3
cd <mirror> && .venv/bin/mutmut results
```

**轮次参数与账本**(2026-11-02, issue `26-11-01-0614` 两件): `set_conf.py` 是**覆盖式重写** `[tool.mutmut]`,
所以 `timeout_multiplier` 必须由它显式写(默认 15.0 = mutmut 自身默认; W5/W6 只在镜像里手工加 `= 2`,
下一次 `run` 就被静默抹掉 ⇒ 超时口径不可复现、TIMEOUT 数无法归因)。`mutants.step -- run --timeout-multiplier X`
可按轮次覆盖; 结果文件头部同时记 `# run <时间> target=... children=... timeout_multiplier=...`,
`# pool <n>: <文件...>`, `# mirror head=... mutmut=<版本>` —— no-tests 是**池的函数**、TIMEOUT 是
**超时倍数的函数**, 账本缺这两项就无法把残留条数归因到「哪一轮的哪套口径」。

```text
# 主线后半段 —— mutants.step -- report / mutants.step -- verify 展开成这几步
# report: 脚本从仓库推进镜像 /tmp(stdin 传内容, 不走命令行参数 —— 多行参数会被登录壳按行拆开)
cat > /tmp/mutants_dump.py < <仓库里的 .commands/mutants/scripts/mutants_dump.py>
cd <mirror> && .venv/bin/python /tmp/mutants_dump.py --status 'survived,no tests' --target-glob '<glob>'
# verify: 逐条候选 —— apply -> 跑全套件 -> 还原(全部在镜像 src/ 上, 不碰主仓库)
# 0) 先量基线: 未变异跑一遍, 收集失败 node id(基线常红也要能出数 —— 本机曾有 3 条平台失败, 2026-10-30 已修绿)
cd <mirror> && git checkout -- src/ && PYTHONDONTWRITEBYTECODE=1 timeout 1200 \
  .venv/bin/python -B -m pytest tests/ -q --no-cov -p no:cacheprovider -rfE --tb=no -n 8
# 1) 逐条: 只看「本次失败 - 基线」是否非空 ⇒ KILLED; **不能带 -x**
cd <mirror> && git checkout -- src/ && .venv/bin/mutmut apply <mutant_id> \
  && PYTHONDONTWRITEBYTECODE=1 timeout 1200 \
     .venv/bin/python -B -m pytest tests/ -q --no-cov -p no:cacheprovider -rfE --tb=no -n 8 \
  && git checkout -- src/
```

**verify 的两条判据**(2026-10-30 修, 之前结构性失效):

1. **差集, 不是「套件有没有失败」** —— 本机 WSL Linux 侧全量套件曾有 3 个既有平台失败
   (`test_alias_fs.py` ×2 · `test_relocate_paths.py` ×1, **2026-10-30 已修绿**), 老口径「有 failed 就算
   KILLED」在那时让**每条**候选恒判 KILLED(全杀 = 没杀)。现在先量基线失败集合, 每条候选只看新增失败 ——
   与基线是否全绿无关, 这才是结构性修法。
2. **不能带 `-x`** —— 它会停在第一条**既有**失败上, 变异体根本没被执行; 实测老口径的输出是
   `1 failed, 1395 passed`(套件 4144 条, 走到 1395 就断了)。

配套: `-B` + `PYTHONDONTWRITEBYTECODE=1` 且开工清 `__pycache__`(防等长替换 + 秒级 mtime 让
CPython 复用上一条变异体的 `.pyc` ⇒ 假 SURVIVED, 见坑档 redverify-pycache-stale-verdict);
单次套件 `timeout`(变异体死循环)超时记 TIMEOUT, 与 APPLY_FAIL / UNKNOWN 一起算**未判定**, 不并进 SURVIVED。

### S4 手工通道: dump diff → 整文件 post-image(不要直接 `git apply`)

mutmut 的 dump 里 `@@` 行号相对**变异后**源码会漂移, 拿整段 hunk 直接 `git apply` 会因大偏移搜索恒失败;
WSL `/mnt/*` 上的文件偶发空读, GNU `patch` 可能读不到内容却返回 `rc=0` —— **假成功**。可靠做法只有一条:

1. 按 dump diff 找到目标行;
2. 在源码里确认该锚点**唯一匹配**(`count != 1` 就停手, 与
   `kb.pit show redverify-anchor-lineendings-global-traffic-monitor-s3` 同一纪律);
3. **整文件拷贝 post-image**(把 diff 的 `+` 侧写成完整文件后 `cp` 覆盖), 不拼 hunk;
4. 以 **post-image 通道的复跑结果**为准 —— 两通道结论不一致时不采信 `patch` 的 rc。

```text
# pytest-gremlins(Windows, 兜底) —— mutants.step -- gremlins 展开成这一条
# 不再手设 TMPDIR / COVERAGE_FILE: TMPDIR 由 tests/unit/_tmp_bootstrap.py 在 pytest 进程内自举探测
# (固定实例目录 <base>/<hash8>/; 外部 TMPDIR 无自举标记 → [WARN] 忽略并接管); gremlins 走 --no-cov 本就不产覆盖率文件
uv run --with pytest-gremlins==1.11.2 pytest <pool...> --gremlins \
  --gremlin-targets=<目标文件> -n 0 --no-cov --gremlin-workers=8
```

**实测锚点**(同一台机器): `infra/versioning.py` + `tests/test_versioning.py`
→ mutmut 155 变异 / 21.6s / 杀 147(存活 7 + 超时 1); gremlins 25 变异 / 11.9s / 杀 25(100%)。
`rules/` 整包一轮 = 3,270 变异 / 7m31s / 55.5%(报告 §07 对照五)。

## 结果怎么读 (`mutmut results` 只有 id, 没有 diff)

`mutmut results` 每行只回 `id: status` —— **没有文件:行, 也没有变异内容**, 光看它没法三分类。
两条路:

1. **要清单 + diff**: `mutants.step -- report`(内部就是 `scripts/mutants_dump.py`, 在镜像里跑)。
   它读镜像的状态缓存、用 mutmut 的 `diff_apply` 现场重放每条变异, 输出 `@@@ <id> :: <status>`
   + unified diff, 并打按状态 / 按模块汇总 —— 三分类就基于这份清单。
2. **要单条**: `cd <mirror> && .venv/bin/mutmut show <id>`。

**状态存在哪**(改脚本 / 排障时要认准):

| 文件 | 内容 |
|---|---|
| `mutants/<源码路径>.meta` | `exit_code_by_key` —— **状态的真身**(每条变异的退出码) |
| `mutants/<源码路径>.spans` | 函数行区间索引 |
| `mutants/mutmut-stats.json` | 函数哈希 / 测试映射 / 耗时(**不含**每条变异的状态) |
| `mutmut-cache.db` | **0 字节, 别被它骗** —— 状态不在这个 sqlite 里 |

**汇总行的 emoji**(`mutmut.stats.emoji_by_status`, 顺序 = `🎉 🫥 ⏰ 🤔 🙁 🔇 🧙`):
🎉 killed · 🫥 no tests(无任何测试覆盖) · ⏰ timeout · 🤔 suspicious · 🙁 survived(有覆盖但没杀掉) · 🔇 skipped。
**`no tests` 与 `survived` 是两类**, 分母不同, 别混着比。

**首轮实测锚点(config 包, 2026-10-08)**: 4,799 变异 / 杀 3,851 / 存活 893 / `no tests` 55 → 杀死率 80.25%;
墙时 294.4s(含 setup), 变异阶段 17.41 变异/s; 补测后同池复跑 22.67 变异/s / 存活 772。

**hr 包首轮(2026-10-10, 大包样本)**: 8,027 变异 / 杀 5,554 / 存活 2,440 / `no tests` 23 / 超时 10 → 杀死率 **69.2%**;
墙时 ≈**96 min**(60 min 撞 timeout 截断 + 35m52s 续跑), 整体 ≈**1.4 变异/s**(比 config 慢约 5x, 且前 85% 快、
长尾慢); S4 抽验 24/24 SURVIVED —— **池宽(15 文件覆盖整包)⇒ 零假存活**, `verify` 在此场景不缩小候选。

### 什么时候**不用** `mutants.step -- verify`(自己写脚本更快 / 更准)

`mutants.step -- verify` 是**按 mutmut 的 id** 工作的: `apply <id>` → 跑**全套件** → 还原。两种情形它用不上或划不来,
这时自己写一份临时脚本(落 `tmp-analysis/`, gitignored)更快:

1. **候选只有「形态」没有 id** —— 真洞 issue 常只写「`_get(...)` 默认值换成 None」「删掉某个关键字实参」。
   手搓同构变异 + 跑**定向池**(实测 ≈3s/条)vs 全套件(≈15s/条), 40 条 ≈2.6min 对 ≈10min, 且同一份脚本
   跑两遍即得「形态复验(补测前存活几条)」+「红验(补测后是否全红)」。
2. **要验的变异工具根本不会生成** —— mutmut 只在现存代码上做变换, 造不出「能让差别显形的输入」
   (如派生值恰等于字段默认时, 删实参是等价变异)。手搓可以自己造变异 + 自己造输入。

**别越界**: 手搓变异**不是** mutmut 编号, 它的条数**不能**报进存活数 / 杀死率; 量化只认 `mutants.step -- run`
同目标同池复跑(规程与锚点纪律见 `mutation-testing` skill 硬约束 13 与「形态级手搓复验」节)。

## 跑完之后: 数字要落到哪几处(收尾别漏)

一轮跑完, 同一批数字有**四个落点**, 各有唯一职责(缺一处这轮不算收尾):

| 落点 | 放什么 | 何时 |
|---|---|---|
| 基线切片 `memory-bank/testing/baselines/<stamp>-mutants-<包>.md` | **完整**实测字段(池 / 变异数 / 杀死率 / 耗时 / 版本 / 真洞数) | 每轮 |
| 任务档案 `memory-bank/tasks/<…>-mutation-audit.md` | 追加一行轮次 | 每轮 |
| **常驻锚 §07 覆盖进度总表** `memory-bank/issues/<stamp>-test-mutation-audit-standing.html` | 该包一行的**汇总刻度 + 切片指针**(日期 / 变异数 / 杀死率 / 轮次 / 状态) | **每轮实施完成后必更** |
| 真洞各自的 issue `memory-bank/issues/` | 每条真洞(填 `doc-refs`) | 有真洞时 |

⚠ **别把切片数字抄进切片之外的正文** —— 回写守卫判据族 B 只允许测试通过数出现在切片里; 常驻锚那张表填的是
**变异数 / 杀死率**(不是 `N passed`), 只做汇总与指针。规程见 skill 的「覆盖进度总表(收尾必更)」节与硬约束 12。

## 环境事实(改脚本前先核; 2026-11-12 S4 起容器口径)

| 项 | 值 | 备注 |
|---|---|---|
| 执行环境 | Docker 常驻容器 `auto-qb-testbed`(`docker exec`) | 容器不在跑先 `commands run test.linux-env`; 镜像内双 venv 3.12/3.13 |
| 镜像仓 | `/root/auto-qb-tests/mutation/<pkg>`(容器 overlayfs, 默认按 `--target` 派生) | `--mirror` 可换; **同 target 并行会话互冲, 各用一份**; 旧 WSL 的 `~/auto-qb-mut*` 与 `/mnt/*` 禁令已随迁移退役(overlayfs 天然满足) |
| 核数 | 8(容器 vCPU 配额) | `--max-children` 默认 3(容器 12G 预算, 还要与并行会话共存, R5) |
| 工具版本 | mutmut `3.8.1` / pytest-gremlins `1.11.2`(Windows 兜底) | 常量在脚本顶部(`MUTMUT_VERSION`; `_ensure_tool` 按版本核对 —— 3.8.0 在 pytest 9.2 上 stats 收集崩); 换版本要同步改这里 |
| 结果目录 | `<系统temp>/auto-qb-mutants`(脚本 `DEFAULT_OUT`) | `--out` 可换; 别落仓内(报告 §10 #7) |

历史(WSL 时代, 2026-11-12 退役): WSL `Ubuntu-26.04`(`--distro` 可换)/ 镜像仓 `~/auto-qb-mut`(WSL 原生 ext4, 别放 `/mnt/*` —— 实测拷 116MB 要 52s)/ 结果目录 `R:/Temp/auto-qb/mutants` / 8 核(`.wslconfig` 限)。

## 排障表

| 现象 | 根因 | 处置 |
|---|---|---|
| `[FAIL] --mirror 收到 Windows 路径` | Git Bash 把未加引号的 `~` 展开成了 `C:/Users/...` | 手工调用时加引号: `--mirror '~/auto-qb-mut'`; 走 `commands run` 不受影响(cmd.exe 不展开 `~`) |
| `0 files mutated` + `could not find any test case` | 旧 `mutants/` 缓存让 mutmut 保留上一次(不同目标)的结果 | 脚本每次已 `rm -rf mutants mutmut-cache.db`; 若仍出现, 核 `--target` glob 是否匹配 |
| `skipping mutation testing because N baseline test(s) failed` | 基线不绿, 工具直接跳过 | 先 `commands run test.quick` 修绿再跑(工具硬要求) |
| 整轮基线红在两条文本层守阵 | `mutants/` 把源码撑大, 读源码文本的守阵误报 | 它们在 `set_conf.py` 的 `DEFAULT_DESELECT`; **测试文件拆分后路径会漂移**(`test_web.py` 已拆成 `tests/test_web_*.py`), 报错时按新路径改这张表 |
| 注册表类守阵(如 `test_actions_registry_complete`)在 clean test 里红, 但手跑 `mutants/` 树是绿的 | `process_isolation=fork` 继承的调用形态 | 已固定 `forkserver`(`set_conf.py` 硬写) |
| 覆盖率闸 `FAIL Required test coverage of 98% not reached` | 子集跑必然不满足全库闸 | 已固定 `--no-cov`(`set_conf.py` 的 `pytest_add_cli_args`) |
| WSL 整体失去响应(WSL 历史) | WSL 形态专属: 目标太大 / 池太宽 / `--max-children` 拉满 | 当时 `wsl --shutdown` 救回; 回按包 + 定向池 + `--children 3`。**容器现役口径**(2026-11-12 S4 起): `docker restart auto-qb-testbed`(镜像仓在可写层, restart 保留; 容器重建才丢且 setup 可重建) |
| `exec python: not found`(wrapper 端到端用例)(WSL 历史) | WSL 形态专属: WSL 里通常只有 `python3` | 当时 `mutants.step -- setup` 已补 `~/.local/bin/python` 软链(幂等)。**容器现役口径**(2026-11-12 S4 起): 一律 `.venv/bin/python`, 软链 shim 已删, 不再有此面 |
| `mutants.step -- status` 恒报 `mutmut=no`(实际已装) | 容器形态(docker exec bash)无壳层 cwd 失真 —— `$()` 现为**正确形态**(2026-11-12 S4 起脚本已回归常规写法); 多半是**版本不匹配**: `_ensure_tool` 按版本核对, 镜像里躺旧版 mutmut(如 3.8.0)会判未就位 | 核镜像内实际版本(`docker exec auto-qb-testbed bash -c 'cd <mirror> && .venv/bin/mutmut --version'`)与 `MUTMUT_VERSION` 是否一致, 不符重跑 `mutants.step -- setup`。历史(WSL 形态, 2026-10-08 曾因 zsh `$PWD`/`$()` 失真把回显改成 `cd {mq} && <直接命令>` 特化形态)见坑档 `kb.pit show mutants-wsl-shell` |
| 复跑时新加的守阵"没生效"(存活数不降) | `mutants.step -- run` 默认 `git checkout -q -f -B develop FETCH_HEAD`, 会把镜像里**未提交的测试改动冲掉** | 先把新测试 `cp` 进镜像 `tests/`, 再 `mutants.step -- run --no-refresh`(跳过刷新) |
| 想看某条变异的 diff / 想批量三分类 | `mutmut results` 只有 id, 没有 diff | 用 `mutants.step -- report`(带 diff 的清单 + 按状态/按模块汇总); 单条用 `mutmut show <id>` |
| `verify` 输出**全是** KILLED(尤其「全杀」) | 老口径拿「套件里有 failed」当 KILLED, 而本机 Linux 侧基线本来就红(当时 3 条平台失败) ⇒ 恒真 | **已修(2026-10-30)**: 判据改「本次失败 - 基线失败」差集; 若又见到全杀, 先看输出里 `[baseline] 既有失败 N 条` 是否合理, 并核命令是否被改回带 `-x` 的写法 |
| `verify` 报大量 `TIMEOUT` / `UNKNOWN` | 变异体死循环, 或套件在收集期就崩(没有汇总行) | TIMEOUT 抬 `--suite-timeout`; UNKNOWN 先手工跑一遍该变异体看真实报错 —— 两者都是**未判定**, 别当 SURVIVED |
| 基线缓存与镜像树对不上 | 用 `--no-refresh` 且手改过镜像 `tests/`(缓存键只有 镜像HEAD+并行度) | `--recompute-baseline` 强制重跑基线 |
| `verify` 跑得极慢 / 想中断 | 每条候选都要跑一遍**全套件**(实测 ~15s/条), 外加一遍基线 | 先 `mutants.step -- report` 再用 `--only-status` 或手挑把候选缩小; 中断后重跑同一命令自动续(结果文件按输入清单定名, 已判定 id 跳过; `--fresh` 重头) |
| 想用「本地新守阵」而不是 develop 的测试跑 verify | `verify` 默认刷新镜像(测试 = develop) | 加 `--no-refresh`(镜像里是什么测试就用什么) |
| 跑到一半崩在 `FileNotFoundError: mutants/.../<file>.meta` | **并行会话**共用同一镜像, 对方的 `mutants.step -- run` 执行了 `rm -rf mutants`, 删掉你正在跑的 `.meta` | 每会话用**专用镜像** `--mirror '~/auto-qb-mut-<pkg>'`(`report` / `verify` 带同一个); 并存时降 `--children`(实测 4+4 会互相拖慢)。判别与处置见坑档 `kb.pit show mutants-shared-mirror` |
| 大包单轮被 timeout 截断(合并前 7200s, 现役族命令 14400s) | 合并前 `mutants.run` 的 `timeout = 7200`; 大包实测会超(hr: 8,027 变异 ≈96 min) —— 四个子步合并为 `mutants.step` 后族 timeout 取最坏值 14400, 7200 仅为历史口径 | **别从零重跑**: 在镜像里 `cd <mirror> && .venv/bin/mutmut run --max-children 3` **续跑**(mutmut 对未变函数保留既有 `exit_code`, 跳过已有结果, 与整跑等价); 更稳的是按模块切 |
| `only_mutate` 不是你设的目标 / `mutants/` 下出现别的包 | 同一个镜像被**另一个会话**改过配置 | 同上: 用专用镜像; 排障时先 `grep -m1 only_mutate <mirror>/pyproject.toml` 核对 |
| 换目标跑 verify 全是 `APPLY_FAIL` | 上一轮 `mutants.step -- run` 的 `rm -rf mutants` 清掉了该目标的注册表 | 先对目标重跑 `mutants.step -- run`; `cmd_verify` 开跑前预检注册表并直接失败提示(**0 字节空注册表同样拦**, 提示「注册表为空」) |
| verify 结果里 `APPLY_FAIL` 一直不减少 | 旧逻辑把 APPLY_FAIL 当成「已验」跳过 | **已修**: `_done_ids` 把 APPLY_FAIL 与 TIMEOUT/FLAKY/UNKNOWN 一起视为未判定, 重跑自动重试 |

## 本会话验证到哪一步(诚实交代)

- **端到端跑通**: `mutants.step -- run`(mutmut)与 `mutants.step -- gremlins`(Windows)都真跑过并拿到汇总。
- **config 首轮(2026-10-08)把主线全链走了一遍**: `mutants.step -- setup`(真跑 `git clone` 分支, 12s) ·
  `mutants.step -- run`(4,799 变异 / 294.4s) · `mutants.step -- report`(导出 827 条带 diff 的清单 + 汇总) ·
  `mutants.step -- verify`(逐条 apply → 全套件 → 还原, 14s/条, 274 条) · 补测后 `mutants.step -- run --no-refresh` 复跑。
  ⇒ `report` / `verify` 与 `setup` 的 clone 分支都**已实测**, 不再是"只验构造"。
- **仍未验**: `--out` 之外的落盘路径。(`mutants.step -- status` 的 zsh `$()` 失真已在 2026-10-08 修复并实测复验, 见排障表。)
- 首次在新机器上真用 `mutants.step -- setup` 若失败, 先核: Gitee 可达 / 镜像路径没写错 / WSL 发行版名对得上。

## 族命令 `mutants.step`: 六步的「何时用」与「注意」原文(2026-12-09 迁入)

六步并成一条族命令 `mutants.step`(`family = true`, timeout 14400, 取族内最坏值)。调用形态:
`commands run mutants.step -- <子命令> <args>`, 子命令写在 `--` 之后第一位, 不设默认值。
下面每步的「何时用」与「注意」逐字保留原 task 块的文案(只加步骤标签, 不改字); 用代码块包裹以防
`<dump.txt>` 这类尖括号被 Markdown 当标签吃掉。

```text
=== setup (原 setup 子命令) ===
何时用: 首次跑之前 / 镜像仓落后时: 建或刷新容器内镜像仓(git clone|fetch) + cp 模板 venv + delta + 装 mutmut
注意:   幂等。镜像仓默认按 --target 派生 /root/auto-qb-tests/mutation/<pkg>(容器 overlayfs 单根; 旧 WSL 的 /mnt/* 禁令在此天然满足), --mirror 可指名。venv = cp -a 模板(/opt/venv-3.13) + uv export/pip delta(不用 uv sync, R4 机制事实), mutmut 按版本核对后经烘焙国内索引装进镜像仓 venv(不在模板 venv 里)。首建实测(2026-11-12): 整条 22s = clone 13.5s + cp 模板 venv 0.4s + export/pip delta ~0.1s + mutmut 首装 ~7s; 镜像仓 setup 后 ≈280M, 跑一轮后 ≈378M。镜像仓在容器可写层(无卷挂载): docker restart 保留, 容器重建才丢, 丢了重跑本命令即可(R8)。mutants.step -- run 会自己确保镜像仓, 这条只在想单独预热时用。容器不在跑时先跑 test.linux-env(不再像 WSL 时代那样降级 gremlins —— gremlins 现在只是 Windows 侧交叉验证面)

=== run (原 run 子命令) ===
何时用: 定期审计: 对某个包/模块跑一轮 mutmut(容器) —— 按包/按模块 + 定向测试池
注意:   用法: commands run mutants.step -- run --target '**/config/*.py' --pool tests/test_config.py tests/test_config_schema.py [--children 3] [--timeout-multiplier 15]。**池必须是定向的几个测试文件**; 不给 --pool 会用全 tests(会打挂宿主)。目标 glob 相对仓库根; 镜像仓默认按 --target 派生 /root/auto-qb-tests/mutation/<pkg>(每目标一份, 冲突面按目标隔离收窄; **同 target 的并行会话仍互冲 —— 多 clone/多会话并行时用 --mirror 各占一份镜像仓**), --mirror 可指名容器内绝对路径。退出码非 0 = 基线不绿/池空/配置写错, 输出自带原因。**timeout_multiplier 显式写进 [tool.mutmut] 并记进结果文件头** —— 只在镜像里手工加的值会被下一轮 set_conf 覆盖抹掉(W5/W6 实证), 超时口径不可复现; no-tests 是池的函数、TIMEOUT 是超时倍数的函数, 账本缺这两项就无法归因。**大包单轮可 >60 min**(hr 24 文件 / 8027 变异实测 ≈96 min) —— timeout 已从 3600 抬到 7200; 被截断后可在容器里 `docker exec auto-qb-testbed bash -c 'cd <镜像仓> && .venv/bin/mutmut run --max-children 3'` 续跑(见包内 references/why.md; 不带会按容器 os.cpu_count()=8 续跑, 4 路并发峰值曾 OOM —— 与 skill 硬约束 15/6 同口径), 更稳的是按模块切。跑完记得三分类存活变异(机器提名 + 手工确认), 别把存活清单当缺口单 —— 见 skill 与 kb.pit show mutation-pool-artifact。**目标必须有可变异的语句面**(分支/默认值/字符串字面量等真实逻辑) —— 纯 Protocol/常量单点模块会生成 **0 变异**, stats 阶段报「no test case for any mutant」提前收工, 看着像环境坏了(2026-11-12 冒烟先撞 clock.py 全文件 0 变异, 换 versioning.py 一轮就通); 开跑后注册表空(mutants/ 无 .meta)= 中招, 换目标别修环境

=== report (原 report 子命令) ===
何时用: 首轮跑完: 把存活/未覆盖变异导出成**带 diff 的清单** + 按状态/按模块汇总(mutmut results 只回 id, 没法三分类)
注意:   用法: commands run mutants.step -- report --target '**/config/*.py' [--status survived,no tests] [--limit N]。**只读**镜像里上一轮的缓存, 不刷新镜像、不跑变异(--target/--mirror 与 run 同口径定镜像仓)。产物落 <out>/<stamp>-<slug>-mutants-dump.txt(每条 = id + status + unified diff), 汇总(按状态 / 按模块)打在 stderr。下一步把它喂给 mutants.step -- verify

=== verify (原 verify 子命令) ===
何时用: S4 手工确认的机械化: 对候选逐条 `mutmut apply` -> 跑**全套件** -> 还原, 记 KILLED(假存活) / SURVIVED(真洞候选)
注意:   用法: commands run mutants.step -- verify --from-report <dump.txt> [--only-status survived] [--workers 8] [--suite-timeout 1200] [--recompute-baseline] [--fresh] [--no-refresh]。**这是整轮的时间大头**(实测 ~15s/条) —— 先用 --only-status 或手挑把候选缩小。**判据是差集不是「套件有没有失败」**: 开跑先量一遍未变异套件的**基线失败集合**(不要求基线全绿), 每条候选只看「本次失败 - 基线」是否非空 —— 否则基线常红会让每条候选恒判 KILLED(全杀 = 没杀)。基线按 镜像HEAD+并行度 缓存, 换 HEAD 或手改过镜像树用 --recompute-baseline。另: 不带 -x(会停在既有失败上)、带 -B 并先清 __pycache__(防 .pyc 复用上一条变异体); 全套件带 AUTO_QB_TESTBED=1(挂钟基准按 testbed 档判, 与 test.linux 同口径)。APPLY_FAIL / TIMEOUT / UNKNOWN 是**未判定**, 不算 SURVIVED。幂等可续跑(结果文件按输入清单定名, 已判定 id 自动跳过, --fresh 重头)。会刷新镜像仓并在镜像 src/ 上 apply/还原(不碰主仓库)。

=== gremlins (原 gremlins 子命令) ===
何时用: Windows 侧兜底 / 交叉验证: 想用第二个工具核对杀死率(不进容器, 走宿主 uv run)
注意:   用法: commands run mutants.step -- gremlins --target src/auto_qb/infra/utils.py --pool tests/test_utils.py。工具走 `uv run --with pytest-gremlins==1.11.2`, **不写进 pyproject**(主仓库依赖面不动)。算子面比 mutmut 窄(无字符串/语句删除), 分数与 mutmut 分母不同, 别横向比

=== status (原 status 子命令) ===
何时用: 轮次之间回看: 镜像仓 HEAD / mutmut 是否就位 / 上一轮未杀死条数
注意:   只读。不带 --mirror/--target 时列出 /root/auto-qb-tests/mutation/ 下全部镜像仓(每仓一行 head + 未杀死数); 给其一则回显该仓明细(路径/HEAD/mutmut 就位/mutants/ 体积/only_mutate/最近一份结果文件)
```

上面文案的命令写法已随族命令合并统一为 `commands run mutants.step -- <子命令> <args>`; 合并前的旧 id
只作历史留痕(见 HANDOFF), 不再在现役文档里出现。族命令统一取最坏值 14400s
(快步骤护栏放宽是计划已接受的代价)。
