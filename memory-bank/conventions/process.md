# 流程约定 (dry_run / 幂等 / Git / 闸门)

> 摘要: dry_run 纪律、幂等与去重、Git 约定、提交闸门自动执行。
> 触发: dry_run, 幂等, 去重, Git 约定, 提交闸门

## dry_run 约定

- `dry_run` 逐层传递 (task.handler(task, dry_run) → execute(ctx.dry_run) → 各调用点)。
- 判定在**调用点**: `if not dry_run: api.xxx(...)`; QbApi Facade不感知 dry_run。
- dry-run 下动作仍返回 ActionResult (ok/skip), 但**不写** `record_execution` (条件: `not ctx.dry_run and ok_action`)。
- 分组/曲线等内置功能同样 dry_run 只打日志 (曲线 dry_run 还会跳过读当前值)。

## 幂等与去重约定 (设计原则 #1)

- 动作天然幂等: 先查后做 (标签已存在→skip, 状态相同→skip, 限速相同→skip)。
- 窗口语义 (每天一次) → `record_execution`/`get_exec_record` (state_file), 键 `{rule}:{hash}`。
- **不能**用 run_count/循环次数表达窗口语义。

## Git 约定 (观察自 git log)

- **开工前先同步分支 (2026-09-19 用户指定)**: **无论只读分析还是改文件**, 会话开工第一步必为 `commands run my-commit-flow.sync` (自动 fetch + 快进 / 分叉自动 rebase; 判据与核验内联在脚本里, 不手工做); **禁止在落后的分支上工作**。**唯一例外 (2026-11-04): 派生的只读评审子代理** —— 同步是主会话开工动作, 其 git 状态不动, 评审基准取派遣单三钉(开工自检已随 D10 退役); 可写子代理不豁免。细则见 `AGENTS.md`「会话协议 · 开始」与「提交/PR」—— 该规则仍是**多处入口** (`AGENTS.md` / `.agents/skills/memory-bank/SKILL.md` / `.github/instructions/ai-lib.md` / `memory-bank/conventions/collaboration.md` / `kb.pit show sync-pull-cd950a26c4` / `kb.pit show request-boundary` / `.agents/skills/deps-upgrade/SKILL.md`; `.github/copilot-instructions.md` 2026-10-06 起为纯指针), **改规则必须一次改全**, 本文件只留指针不复述。
- **push 口径单点定义在 `AGENTS.md`「提交/PR」** (2026-09-19 起: "提交" = commit + 推送)。本文件不复述, 免得第三次漂移。
- 分支: `develop` 开发 (协作主线, 统一以 Gitee 的 `develop` 为准), `master` 主干。
- 提交信息: **格式单点定义在 `AGENTS.md`「提交/PR」**(gitmoji + 中文); 本文件不复述。选 emoji 走 [gitmoji skill](../../.agents/skills/gitmoji/SKILL.md)。
- 格式化可单独成提交 ("格式化代码"/"格式化测试代码")。

## 提交闸门自动执行 (2026-09-22 实施)

- **命令固定就标 `auto = true`** —— 由预检**真的执行**, 红了即 STOP(退出码 1); 只有需要人读输出做判断的才留 `auto = false`(只打印)。判据: 闸门存在的意义是不让步, 执行权留在记忆里等于没装。
- **占位符由预检展开**: `<root>` / `<skill-dir:NAME>` / `<changed:GLOB>` / `<each:GLOB>`; 展开不了即 **STOP, 不降级成打印**(降级 = "看起来跑过了")。自造占位符不会被猜。
- **kb 闸门按改动收窄 (2026-11-09, 计划 26-11-09-0559)**: kb 链的 `timekit.py --check --files <changed:memory-bank/**>` 与 `check_html.py --check <changed:**/*.html>` 只扫本次改动; 脚本无参调用与 `kb.check` 仍全量兜底(守阵钉住「无参=全量」)。复跑阶段 rebase 合入的 `memory-bank/**` 与**全仓 HTML**(含 `src/**`、`resources/**` 等非 KB 路径)经 `ctx["changed_extra"]` 并入 `<changed:>` 展开, `<each:>` / 命中判定 / 暂存清单不受影响。**聚合语义闸门不吃这份补集**(issue 26-12-12-1310): `kb.gate` 判的是本批有没有记账事件, 合流复跑那一轮由 `commit.py` 另行递本批清单(清单文件)与提交前 HEAD 基线; 把远端合入面喂给它, 等于把别人的档案判成本批漏记账, 细则在提交流水线的 `references/pipeline.md`。`<changed:>` 展开后超 8191 字符: 逐文件检查类闸门(缺省 `shard = true`)先分片, 分片仍超限即 STOP; 聚合语义闸门(配置显式 `shard = false`, 如 `test.pkg.scoped` 要按完整包集合判「≥2 包并集」)不分片, 超限直接 STOP。
- **未知键 / `timeout` 非法 → STOP**: 闸门很贵, 拼错键让它静默失效比报错坏得多。代价: 新增配置键必须先加进 `KEY_DEFAULTS` / `GATE_KEYS`。
- **测试跑两次, 不是一次**: ① 改完代码、**回写知识库之前** ② `commit.py` 内部提交前。第一次必须在回写之前 —— 测试带文档守卫(会读 `memory-bank/`), 回写后跑会分不清红的是代码还是文档。S6 推送前由 `push.py` 内嵌 `--no-auto` 只核状态(脏 / 上游 / 红线 / 镜像), 不跑闸门。
- **格式化类闸门必须在逐路径暂存之前**: 格式化会让已 staged 文件与 index 不一致, 必须重新 `add`。
- 字段与占位符的**机制**见 `.commands/my-commit-flow/references/config.md` 与其 `scripts/test_pipeline.py`(全量守阵); 本仓库的**取值**在 `.commands/my-commit-flow/.my-commit-flow.toml`; 设计取舍见 `memory-bank/plans/26-09-22-0812-commit-gate-auto-run-plan.html`。(包内 `README.md` 只是索引 —— 日常走 task id, 别整读。)
