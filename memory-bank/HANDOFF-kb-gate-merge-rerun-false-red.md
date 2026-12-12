# 交接文档: kb.gate 合流复跑假红修复(issue 26-12-12-1310)

> **交接时间**: 2026-12-12 21:14(用户指示: token 不足, 快速收尾)
> **分支**: `handoff/kb-gate-merge-rerun-false-red`(已推远端, 基于 develop `47d267df`, 只有本批一笔提交)
> **一句话现状**: 修复、守卫、文档回写都做完了, 全量闸门最近一次全绿; **code review 没有收尾、收口记账没有做**, 提交是按用户指示用原始 git 做的, 不带 `Review:` trailer。

## 0. 必读(按序)

1. 本文件
2. `memory-bank/issues/26-12-12-1310-bug-kb-gate-merge-rerun-false-red.html` —— 现象、复验更正、两层根因、实际修法与验证方式(§07)
3. `commands run kb.pit show commit-gate-rerun-false-red` —— 坑档(触发 / 诊断 / 修法 / 守阵)
4. `memory-bank/tasks/26-12-12-1310-kb-gate-merge-rerun-false-red.yaml` —— 任务档案, steps = verify / fix / guard / close, 前三步 done, close 仍 open
5. `.commands/my-commit-flow/references/pipeline.md`「聚合语义闸门在复跑轮吃什么」一节

## 1. 现在是什么状态

| 项 | 状态 |
|---|---|
| 修复(闸门脚本 + 提交流水线) | 做完 |
| 守卫(闸门单元测试 + 提交流水线端到端用例) | 做完, 含变异实测 |
| 文档与回写(issue / 坑档 / 流水线文档 / 配置注释 / 编码坑复发记录) | 做完 |
| 全量闸门 `ship.gate` | 最近一次全绿(同步到 `47d267df` 之后跑的); 包测试全量同轮全绿 |
| code review | **未收尾**, 见第 5 节 |
| 收口记账(`kb.step close` / `kb.wrap`) | **未做**; task 与 issue 仍是 In Progress |
| 合回 develop | 未做, 等用户决定 |

交接前新增的两份 Markdown(本文件与工作流程报告)加入后**没有重跑闸门**。

## 2. 接手后按序做什么

1. 在自己的 clone 里取分支: `git fetch origin` 后切到 `handoff/kb-gate-merge-rerun-false-red`。
2. 跟上 develop: 本批基于 `47d267df`, 之后 develop 可能又有提交。本批文件与 `47d267df` 之前的远端提交(删除确认框前端改动)没有重叠, 更晚的提交未核对, rebase 时留意冲突。
3. 补做 code review。本批提交没有 `Review:` trailer, 所以评审锚点仍是最近一条带 `Review:` 的提交, 本批改动完整落在评审范围内, 不需要额外操作:
   - `commands run ship.gate` → `commands run review.pack`(约 1370 行, 超过 400 行, 派发数至少 2)
   - `commands run review.dispatch --faces 正确性,安全,测试缺口`
   - **三个评审面并行派**, 不要串行(原因见第 6 节)
   - `commands run review.dispatch.verify --phase post --control-manifest <dispatch 打印的哈希>`
   - `commands run review.findings.ingest` → `review.findings.disp` → `review.findings.counts`
4. 评审有发现就修; 修复后按扳机定去留(增量超过 30 行、有 blocker 修复、触敏感面, 任一命中就要复评)。
5. 收口记账: `commands run kb.step -- kb-gate-merge-rerun-false-red close done --evidence '...'`(会把 task 和 issue 翻成 Done), 再 `commands run kb.wrap --topic kb-gate-merge-rerun-false-red --did '...'`。
6. 提交并合回 develop: 提交信息带 `Review:` trailer(五个值取 `review.findings.counts`), 走 `ship.commit`。**提交和合回方式都要先问用户**, 「继续」「你看着办」不算授权。

## 3. 改了什么(按文件)

| 文件 | 内容 |
|---|---|
| `.agents/skills/memory-bank/scripts/check_commit_gate.py` | 提交闸门: 清单文件通道、基线钉子、空清单按来源裁决、三处 fail-closed 边界、git 调用收口到 `_git` 并显式 UTF-8 解码 |
| `.commands/my-commit-flow/scripts/commit.py` | 合流复跑轮(步骤 6b): 把**本批文件**写进 `.git/kb_gate_batch`, 经 `COMMIT_FLOW_GATE_BATCH_FILE` 递给闸门; 基线沿用 `COMMIT_FLOW_GATE_BASE`; finally 里清理 |
| `.commands/my-commit-flow/scripts/test_commit.py` | 新增 9 条用例(其中 7 条真跑编排和真闸门脚本), 头部「测试计划」已同步 |
| `tests/unit/test_memory_bank_commit_gate.py` | 闸门单元测试重写并新增(清单文件、空清单边界、基线钉子、status 行解析、悬空符号链接、UTF-8 解码口径), 加了 autouse 夹具清继承的环境变量 |
| `.commands/kb/config.toml`、`.commands/my-commit-flow/.my-commit-flow.toml` | `kb.gate` 的 when / note / 注释同步 |
| `.commands/my-commit-flow/references/pipeline.md`、`memory-bank/conventions/process.md` | 约定: 聚合语义闸门不吃远端合入面 |
| issue HTML、task YAML、坑档 `memory-bank/pitfalls/_data/git/commit-gate-rerun-false-red.yaml` | 回写与立档 |
| `memory-bank/pitfalls/_data/ops/console-encoding-python-utf-8-text-true-locale.yaml` | 编码坑复发记录(`kb.pit recur` 写入; 工具会把整份 yaml 重新序列化, diff 看着像整文件改写, 实际只多一条复发记录) |
| `tests/unit/test_kb_pit_find.py`、`tests/unit/test_kb_pit_index.py` | 坑档条数钉值加一 |
| `memory-bank/testing/flaky-ledger.md` | 按先例登记一条无关的偶红用例 |

## 4. 设计要点(别改坏)

- **修法方向**(两轮 grilling 拍板): 合流复跑那一轮闸门真判本批 —— 清单 = 本批文件(与首轮同一份), 基线 = 提交前 HEAD。远端合入面只喂逐文件闸门的 `<changed:>` 展开, 不进闸门清单。
- **闸门侧边界**:
  - 清单文件设了却读不到、清单里有路径不在工作区、`git status` 有行解析不出路径或对不上工作区: 退出码 2, 不当空清单。
  - 可判清单为空时: status 一行都没报才放行; 只有删除件或悬空符号链接判红; 位置参数为空判红。
  - 基线钉子只认 40 位哈希且本仓读得到, 否则回落 HEAD(只会更严)。
- **清单通道的主守阵是真红对照** `test_post_rebase_rerun_real_kb_gate_catches_broken_batch_archive`: 坏档案折进提交、树是净的, 复跑仍须红。绿用例证明不了这条通道在干活(不递清单时树净也放行)。
- **两条通道变量会随进程树传进闸门里的测试**: 闸门单元测试文件有 autouse 夹具清理; 提交流水线的契约用例开头调 `_scrub_pipeline_gate_env`。以后新增跑闸门的测试必须同样处理, 否则只在分叉提交的复跑轮冒红。
- **授权范围**: 读和改 `.agents/skills/memory-bank/scripts/check_commit_gate.py` 的授权是用户在本会话 grilling 第一轮给的, 范围是这个 issue。本文件不构成授权, 新会话里要向用户重新确认。

## 5. 评审历史与本批的未完成项

- 评审一共派过四轮, **没有一轮有效收尾**, 所以评审凭证拿不到。
- 第一轮完整评审提了 12 条发现, 全部处置过: status 行解析不出当无改动、超大清单先读后判、清单路径校验、拒绝信息不回显内容、测试清继承变量、清单缺路径判红、真红对照重写、中文路径用例、引擎路径用例、崩溃清理用例等。
- 之后一轮复评有一个评审面交回 2 条小问题, 也已修(悬空符号链接批次判红、坑档守阵指向真红对照)。
- 已知的设计取舍(评审没有列为发现): 复跑轮如果整条清单变量没传到, 闸门在净树上按「git 无改动」放行, 靠真红对照和经引擎真跑的用例兜底, 文档里写明了。
- 本 clone 的 `.review-cache/findings/47d267dfe420/r1` 是半开轮(三个评审面过了开工自检后被用户中止, 没交发现)。这个缓存是 clone 本地的 gitignored 文件, 不随分支走。

## 6. 计划外发现与踩过的坑(都没动, 入池要先问用户)

**计划外发现**

- 没有在真实的多 clone 环境里制造一次分叉提交来复现整条链路; 依据是端到端用例在临时仓库里跑的是同一条编排和同一个闸门脚本。
- 全仓文本子进程守卫 `test_repo_text_subprocess_calls_pin_utf8` 不扫 `.agents/skills/`, 评审建议扩面, 没做。
- 三个遗留的 `.md` 坑档文件让 `kb.pit check` 报 obsolete(存量, 非本批引入): `memory-bank/pitfalls/kb/review-dispatch-face-name-void.md`、`memory-bank/pitfalls/kb/review-rerun-leaves-zombie-round.md`、`memory-bank/pitfalls/testing/e2e-phase-only-beat-merge-slow-raf.md`。
- `memory-bank/testing/flaky-ledger.md` 超出字符上限 4 个(8,004 对 8,000), 其中一行是本批按先例登记的。规程要求另开会话清理。

**踩过的坑**

- 评审面串行派, 每面约 20 分钟, 远端在窗口内被别的 clone 推进, 后开的评审面开工自检报 STOP, 整轮作废, 已跑完的面白跑。本会话发生了两次, 所以第 2 节要求并行派。
- 评审锚点是「最近一条带 `Review:` 的提交」, 别人的提交会让锚点前移, 评审缓存按锚点分目录, 旧锚点下的发现不进新批的台账。
- 改了闸门脚本或测试先跑 `commands run dev.fmt -- <文件>`, 否则全量闸门的格式化步骤会改文件。
- `kb.gate` 的 `when` 有 80 字符上限, 改 note 时别把 when 写长。
- 编码坑档的 id 是 `console-encoding-python-utf-8-text-true-locale`(`utf-8` 带连字符)。
