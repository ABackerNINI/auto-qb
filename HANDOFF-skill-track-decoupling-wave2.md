# 交接：技能轨道解耦改造 · 波次 2（wave2-decouple）

> 临时交接件，专题收口后可删除。波次 1 已随本分支提交并推送，未合并 `develop`。
> 唯一依据：`memory-bank/plans/26-12-28-0236-plan-skill-track-decoupling.html`（§04 波次 2、§06 D6–D12/D21、§07 风险）。
> 任务档案：`memory-bank/tasks/26-12-28-0236-skill-track-decoupling.yaml`（`wave1-relocate` 仍 Open，见 §3 验收保留）。

## 0. 一句话现状

分支 `impl/skill-track-decoupling-wave1`（基于 `aca5f30b`）完成波次 1 的机械归位（1a–1d），本仓行为零变化；波次 2 的**代码去依赖**尚未开工。波次 1 的验收保留项（4 个单元单拷空目录未全绿）正是波次 2 要消除的既有跨单元依赖。

## 1. 分支与提交纪律

- 分支：`impl/skill-track-decoupling-wave1`，远端已推送，**不要合并到 develop**，由用户决定何时合。
- 提交：只认用户显式「提交」触发词；经 `commands run ship.commit`（消息写 `.git/COMMIT_MSG_AI.txt`），且提交前必须按 code-review skill 完成分批评审并写 `Review:` trailer。
- 红线：`config.yml`、`auto-qb-data/` 禁改禁提交；禁一切 `taskkill`；禁对其它 clone 写操作；范围守恒（计划外缺陷入池 `memory-bank/issues/`）；项目专属包不动（`.commands/` 下 `cpp dev env git gtm-cpp mutants real test`）。
- 会话协议：开工先 `commands run my-commit-flow.sync`（每会话一次），收尾 `commands run kb.wrap`；代码/配置/文档一律经 `commands run <task>`，不裸跑等价物。

## 2. 波次 1 已落地的成态（波次 2 的起点）

### 2.1 命令面与引擎
- 引擎 `.agents/skills/commands/scripts/_config.py`：`load_tree` 增扫 `.agents/skills/*/commands.toml`；全树 `[pack].name` 唯一、可异于目录名；「包名=目录名」只约束 `.commands/`；新增 `<pack-dir>` 占位符；`.commands/` 缺失时仍可加载内嵌包；包名/task 撞车即 STOP。
- 内嵌命令注册（5 个 skill）：`memory-bank/commands.toml` (`name=kb`)、`code-review/commands.toml` (`name=review`，另含 `lane.toml`)、`commands/commands.toml` (`name=commands`)、`release/commands.toml`、`ui-design/commands.toml`。
- 命令清单 `commands list --all` 与迁移前逐字对账：**仅三处改名 + 一条新增** —— `doc.caps→kb.caps`、`doc.links→kb.links`、`doc.drift→commands.drift`，新增 `commands.sync-skills`；总数 104→105。波次 2 必须保持这份清单不变（2a/2b/2c/2e 的展开等价按此对账）。
- 根 `scripts/` 三个轨道工具已归位：`check_context_caps.py`→`.agents/skills/memory-bank/scripts/`；`check_command_drift.py`、`sync_agent_skills.py`→`.agents/skills/commands/scripts/`；配置预算/漂移/同步外置到各自 `config/project.toml`；`.agents/skills/.config/sync.toml` 已删并合并。
- `scripts/command_cache.py` 与测试选择图四个脚本（`test_selection.py`、`collect_test_selection_map.py`、`replay_test_selection.py`、`aggregate_test_context_lines.py`）是项目测试基建，留项目侧不动。

### 2.2 测试归位与两桶解散
- `tests/kb/`、`tests/project/` 已不存在；本体测试迁入 `.agents/skills/<skill>/tests/`；memory-bank 自带 `tests/fixtures/corpus/` 静态语料，全部进程内；D8/D9 守卫 conftest 与 `kb_test_support.py` 退役（后者随 memory-bank 测试迁作普通支持文件，不再是项目侧真数据守卫）。
- `test_full_reason.py` 改名 `full_wrapper.py`；重复件 `test_commands_engine.py` 等已删；`tests/unit/test_commit_gate_covers_kb_check.py` 改为薄守卫（2 条，只查闸门对 `memory-bank/` 与 `.agents/skills/memory-bank/**` 引用 task id 且三条 kb task 齐备）。
- 分发器 `.commands/test/scripts/commands_scoped.py`：`Plan` 增 `skills` 分支，`.agents/skills/<skill>/**` → 该 skill 的 `tests/`（`-q -o addopts= -n 0 --no-cov`，排除 `ws` 场景套件；无 `tests/` 合法跳过 rc=0，有目录但收集空 rc=5 透传判 FAIL）；`-- --all` = CI 全跑面（各 skill `tests/` + 三个自持包，不含 `ws`）。
- 闸门 `.commands/my-commit-flow/.my-commit-flow.toml`：`test.commands` match 扩到 `.agents/skills/*/*`（排除 skill 根级文件与 `.agents/ui-skills`）；知识库闸门 `match=["memory-bank/*",".agents/skills/memory-bank/*"]`，`run` 只挂 `kb.check` / `kb.docmap` / `kb.anchor` 三条 task id；`active-context` 挂 `kb.active -- --check`；`check_doc_links` 挂 `kb.links`。
- CI `.github/workflows/ci.yml`：Linux/Windows 两个 test job 各加两步直接调引擎 —— `kb.check`、`COMMANDS_RUNNER_JOB=ci-local test.commands -- --all`。

### 2.3 三账对账与真冒烟清单（已写进任务档案 `kb.wrap` 事件）
| 账 | 迁移前 HEAD | 1d 归位后 | 评审修复后（本分支最终） |
|---|---|---|---|
| `def test_`（三棵树合计） | 9665（tests 7527 + skills 294 + .commands 1844） | 9613（tests 7069 + skills 1138 + .commands 1406） | 9634（tests 7070 + skills 1158 + .commands 1406；评审修复 +21） |
| 守卫条数（1d 口径） | 6578（5104 / 125 / 1349） | 6533（4771 / 809 / 953） | 在 6533 基础上补回 tier1 上限守卫 2 条、plan 扫描面红验 1 条、单拷 1 条、配置加载器单测 18 条 |
| CI 收集面 | `pytest tests` 仅项目树 | 9761 = tests 7633 + skill tests 1161 + 3 自持包 967 | 9785 = tests 7634 + skill tests 1184 + 3 自持包 967 |
| 真 git 冒烟 | 20 例 | 20 例 | 20 例（12-22 口径 3 + `ws` 场景套件实测 17；计划中「21 例」为估算，以 collect 实数为准） |

评审修复后实测：`test.full` 7478 passed / 9 skipped（覆盖率 99%）、`test.commands -- --all` 1184 + 961 passed（81+305 subtests）、`kb.check`/`kb.caps`/`kb.links`/`commands.drift` 全绿。

真冒烟 3 例：`test_sync.py::test_diverged_conflict_rolls_back`、`code-review/tests/test_review_pkg.py::CheckTest::test_valid_finding_passes_rc0`、`code-review/tests/test_review_pkg.py::ReviewFinalizeTest::test_finalize_all_closed_prints_trailer_and_passes_gate`；`ws` 场景套件 = `.agents/skills/memory-bank/tests/test_workscenarios.py`（17 例，分发器与 CI 全跑面均排除）。

## 3. 波次 1 验收保留（波次 2 必须接手）

单拷空目录（只带 commands 引擎）实测 **5/9 全绿**：`skill/code-review` 410+81 subtests、`skill/commands` 97、`skill/deps-upgrade` 29、`skill/release` 85、`skill/ui-design` 11；`commands list --all` 均 rc=0。其余 4 处均为波次 2 待消依赖或本机沙箱限制，波次 1 未越界修：

1. `skill/memory-bank` 528 passed / 1 failed：`test_memory_bank_docs.py::test_create_issue_type_table_matches_types` 直读兄弟 `create-issue/SKILL.md`（跨单元依赖；2d 纯净度/依赖声明范围）。
2. `pkg/my-commit-flow` 收集期 ImportError：`test_sync.py:168` import 根 `scripts/test_selection.py`（2b 去项目化清单已列）。
3. `pkg/skills` 5 failed：用例断言本仓真实 20 个 skill 列表（2d 自持性守卫范围）。
4. `pkg/host` 1 failed：`test_set_handle_security_info_real_temp_dir_handle_write_readback` 在本机沙箱 `SetSecurityInfo` WinError 1307；主会话复跑 `test.commands -- --all` 时未复现，属环境波动，非迁移引入。

波次 1 的其余判据已全绿：`AGENTS.md` 5098 ≤ 5100 硬上限；`kb.check` / `kb.caps` / `kb.links` / `kb.docmap` / `kb.anchor` / `commands.drift` 全绿；`test.full` 7477 passed / 9 skipped（覆盖率 99%）；`test.commands -- --all` 1161 + 961 passed；分发器红绿（release 路径只跑 85 例、gitmoji 合法跳过、空 tests/ 判红）通过。

## 4. 波次 2 实施清单（按计划 §04，行为零变化）

| 步 | 内容要点 | 验收判据 |
|---|---|---|
| 2a 引擎 runner 契约 | `host = true` → `runner = "<名>"`；引擎只做标记检测并以子进程调用声明 runner 的包入口脚本，透传 argv/stdin/stdout/返回码；约 500 行转发逻辑迁 `.commands/host/`；引擎不再 import 包代码、不改 `sys.path`；引擎 host 测试迁 host 包；合成 runner 包钉契约 | 未标 runner 行为零变化；host 包自带测试全绿；合成 runner 契约红绿；引擎目录 grep 不到包名与项目词；Windows 实机四步（计划 §04 波次 2 表后）为波次 2 翻 Done 前置 |
| 2b my-commit-flow 去项目化 | 同步钩子声明化（`.my-commit-flow.toml` 声明阶段/条件/命令，本仓实例回填 `heal_venv`/`backup`/`disk_dedup`/测试选择图重采；钩子被同步改动则跳过并提示、失败打结论行不吞）；删 `gen_all` 死管线（commit.py、sync.py、review 各一处）；`"test.full"`、基线目录/模板、记账前缀、`.test-reports/last.json` 改配置键且缺省关闭；覆盖率字段是否必填、口径标签两个键(F-07)；裁剪前打印将删清单(F-08，默认值不动) | 本仓实例 `--show-config` 回填原值后输出一致；包内 grep 不到 env/git/test/memory-bank 与根 `scripts/` 路径；空项目里 `my-commit-flow.sync` 正常；两条红绿（钩子被同步改动跳过、钩子非零出红结论行） |
| 2c review 去项目化与闸门 | `PLAN_REL`、红线文案、`FMT_SCOPE`、`dev.fmt`、记账前缀副本收进 `lane.toml`/包配置；`memory-bank/` 闸门 9 行改挂 3 个 task id 已在 1d 完成，本步确认覆盖面为改前超集与三处行为差异（计划 §04 2c）；kb 任务 note 项目层文案清出；review 包代码 grep 不到项目路径 | 覆盖面只在 `kb.check` 一处定义；三处差异写明并接受；review 包代码零项目路径 |
| 2d 项目字面量与纯净度守卫 | `~/.auto-qb/commands-usage` → 中性目录名并一次性迁移流水；引擎、my-commit-flow、`command_cache.py` 的 `AUTOQB_*` 改中性名（仅项目专属 test 包两处文案显式豁免）；每个通用单元补纯净度守卫（项目词清单单点在 commands 引擎 `project.toml`）；三个自持包补自持性守卫 | 各单元纯净度守卫红绿；引擎目录 grep 项目词为空；流水查询读到迁移前记录 |
| 2e 解释器与外部依赖 | `<python>` 占位符取值即当前解释器；57 条 task 行、闸门 36 处（34 条 run 行 + 2 条 `generated_*_cmd`）、`_ship_config` 默认命令替换；memory-bank 在 SKILL.md/PORTING 声明第三方依赖与钉版；skills 包与 ui-design 的 `import yaml` 换 stdlib frontmatter 解析 | `commands show` 除解释器 token 外逐字相同；`config.toml`/`.my-commit-flow.toml` grep 不到字面解释器；frontmatter 三类用例红绿；仅 memory-bank 依赖第三方库 |
| 2f 坑档类目 | 类目进 memory-bank 的 `project.toml`，三处硬编码收成一个读者，缺失回落 7 类并提示 | 换类目只改配置；`kb.find --classes` 输出不变 |

波次 2 行为级红绿（计划 §04 表后）：F-07 覆盖率字段可选/必填、F-08 裁剪前先打印将删清单、F-04 合成 `project.toml` 换类目与回落提示；F-10 已在 1c、F-17 在 2b。

## 5. 环境与坑（少踩）

- 子智能体可能撞 429 频率上限（本轮 1a–1c、1d 各中断一次）；按 `subagent-lifecycle` skill 唤醒原实例续跑，先核对盘面再续，不重做已完成的搬运。
- 本机 Windows 沙箱偶发 `SetSecurityInfo` WinError 1307 与 pytest 全局 tmp 清理 `PermissionError [WinError 5]`；pytest 调试口径 `-o addopts= -p no:cacheprovider --basetemp=...`。
- `commands.drift` 扫描面含 `.agents/skills/**/*.md`（见 `commands/config/project.toml [drift]`）；文档里只写 task id，不手抄命令。
- 编辑 `AGENTS.md` 后必跑 `commands run kb.caps -- --files AGENTS.md`（5100 硬上限，按 `read_bytes().decode('utf-8')` 计，CRLF 每行多 1 字符）。
- `test.commands` 分发器把 skill 与 `.commands` 包分两条 pytest，避免两棵树 `conftest.py` 在 prepend 导入模式下同名冲突；`-- --all` 不含 `ws` 场景套件。
- 每次改完 `memory-bank/` 后跑 `commands run kb.check` 与 `kb.wrap`；基线数字只写 `testing/baselines/` 新切片，正文只引用 `kb.baseline`。
- 2e / R-7 差异实测留痕：`<python>` = 当前解释器 `sys.executable`，配置里不再有 `uv run python`，故子命令不再触发 `uv` 环境同步；引擎本身由 wrapper 经 `uv run` 启动、环境已同步（实测移出 `uv` 后直接以 `.venv/Scripts/python.exe` 跑引擎 `env.version` 仍 rc=0 得 `0.2.0`，而旧 `uv run python` 形态 rc=127 报 `uv: command not found`）。不经引擎直跑 `scripts/` 闸门脚本时须自行先同步项目环境：裸系统 `python` 跑 `check_commit_gate.py --help` 报 `ModuleNotFoundError: yaml`（rc=1），用当前解释器 rc=0；口径同见 memory-bank `references/PORTING.md`「第三方依赖与钉版」。

## 6. 给接手 agent 的第一步

1. `commands run my-commit-flow.sync` → `commands run kb.active` → 读计划 §04 波次 2 与 §06 D6–D12/D21。
2. 在分支 `impl/skill-track-decoupling-wave1` 上按 2a→2f 顺序分批评审推进；每步先补合成守卫再改代码，保持行为零变化与 `commands list --all` 清单不变。
3. 波次 2 翻 Done 前完成 Windows 实机四步复验（runner 契约）并把输出、三处闸门差异、4 处单拷遗留的消解结果记入任务档案。
4. 收尾按 code-review skill 分批评审、写 `Review:` trailer；提交/推送仍需用户显式授权，不得合并 `develop`。

## 7. 波次 1 分批评审闭合表

两轮 3 面（正确性 / 安全 / 测试缺口），引文校验 18/18 通过，blocker 0，修 11 / 入池 6。

| 面 | 发现 | 处置 | 说明 |
|---|---|---|---|
| r1 正确性 | F3 FLAKY_DESELECT 失效 node id；F4 `_kb_checker` 首候选目录错；F5 howto 旧路径；F6 `_common` 旧注释 | 修 | 删失效条目、`parents[2]`、路径与注释回写 |
| r1 测试缺口 | F9 「测试计划」清单守卫漏扫 skill 测试；F10 两条 tier1 上限守卫丢失 + 文档悬空引用；F11/F12/F13 三个配置外置加载器无直接单测 | 修 | 扫描面 2→3（require_plan=False）、补回 2 条 tier1 守卫、补 18 条加载器单测与清单 |
| r1 正确性 nit | F7 `skills.list` note 旧路径 | 修 | 改指现网配置落点 |
| r1 安全 | F1/F2 shell 参数与 `<pack-dir>` 转义 | 入池 | 计划波次 3 F-15 专门修法与红绿守卫承接 |
| r1 测试缺口 | F8 `test.full` 收集面仍只有 `tests/` | 入池 | 计划 1d ⑧ 明确由 CI 两步承接；保持 `test.full` 行为零变化与覆盖率闸口径 |
| r2 正确性 | F17 `commands.drift` 全量触发面漏内嵌 `commands.toml`；F18 `dev.fmt` 闸门漏归位后的 skill `.py` | 修 | 占位符补 `.agents/skills/*/commands.toml`、dev.fmt 补第三条 run 行，同步 `test_pipeline.py` 断言 |
| r2 安全 | F14/F15 同 r1 F1/F2；F16 CI 宿主标记绕过 | 入池 | F14/F15 归 F-15；F16 归计划波次 2 2a runner 契约倒置统一收敛 |

收批 trailer 见本分支提交信息（`Review: 代码配置 · blocker 0 · 修 11 · 入池 6 · 检 18/18 · 派发 3 · 轮 2`；行数与基哈希以提交那一刻机检为准，避免本交接件自指造成哈希漂移）。
