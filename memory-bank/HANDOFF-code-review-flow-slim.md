# 交接: code review 使用面简化(计划 26-12-13-1355) 第 1 批已落地, 第 2-4 批待实施

> 交接原因: 会话 token 额度耗尽。本文给接手的 agent 一份可直接开工的状态与规格。计划本体是唯一权威: `memory-bank/plans/26-12-13-1355-plan-code-review-flow-slim.html`(§03 方案、§04 六批与验收、§06 决策 D1-D18)。本件只补计划里没有的: 实施现状、评审现状、按代码事实改写过的落点、环境纪律。

## 一、状态一句话

计划第 1 批(常数与默认值 + 修复循环)的代码已全部落地并自测通过, 已用原始 git 提交到本地分支 `agentZcode/code-review-flow-slim`(已推送远端同名分支, 非 develop)。**这一笔的评审没有做完**(三面只交回安全面, 正确性/测试缺口因额度未跑), 接手后先补审。第 2、3、4 批未开工。

## 二、分支与起点

- 分支: `agentZcode/code-review-flow-slim`, 起点 develop `09cd7c231656`(2026-12-13)。
- 本地分支无上游追踪; 本批在本地分支上工作, **子智能体开工不需要 `my-commit-flow.sync`**(无远端对应, 跑 sync 会失败或误导)。远端同名分支只为交接推送, 不要把它当 develop 用。
- 每笔完成后用 `commands run ship.commit -- --no-push` 纯本地提交(不同步不推送)。全部完成后用户要求 rebase 到最新 develop 并快进本地 develop, **不推送**, 等提交指令。
- 交付验收: 用户会另行下「提交」指令; 在此之前不要推 develop、不要开 PR、不要合并。

## 三、已完成: 第 1 批(提交 1)

改动 16 个文件, +2047 −440(其中测试约 +1314)。评审包测试 `test.pkg.scoped` 337 passed / 75 subtests; `test.pkg` 全包 874 passed(实施 1a 时); 文档守卫 doc.drift / doc.caps / doc.links / kb.check / kb.docmap 全绿; 全量闸门 `ship.gate` 跑过一轮, 唯一红是坑档指针清单行号过期, 重生成后 `test_kb_pit_migrate.py` 9 条全过。

落地内容(与计划 §04 第 1、2 批对照):

1. **敏感面收窄**(D11, 用户拍板「去掉 state」, 不是计划 §05 建议的保留):
   - `review_content.py`: `is_code_or_config()`(代码/配置扩展名清单 + 按文件名识别的 Dockerfile/Makefile/CMakeLists.txt/.env; 目录排除 `memory-bank/` `docs/` `.review-cache/`); `sensitive_batch()` 成为唯一扫描函数, 三处调用方(pack、提交闸门 `check_review_trace.py`、派遣单 `review_dispatch.py`)全部改为共用。
   - 路径词单一来源: `check_review_trace.py` 的手抄副本已删, 改 import; `SENSITIVE_PATH_MARKERS` 去掉 `state`, 现为 `("credential","auth","token","secret","password")`。
   - 命中率实测(主线 first-parent 498 笔): 旧规则 172 笔 35% → 新规则 88 笔 18%(中间档只扫代码配置仍含 state 是 21%)。
2. **pack 分档**(D3): `review_content.dispatch_faces(total, sensitive)` 固定表 —— ≤400 不敏感派 1(正确性); 只超行数派 2(正确性+测试缺口); 只敏感派 2(正确性+安全); 都中派 3。pack 打印 `分档: 派 N 个 (...)`; 闸门失败文案改为「超限不拆批, 多派评审者」。
3. **并行派遣文字**(D9): `mechanics.md` 改为默认并行、被拒单独重派; 坑档 `kb-subagent-concurrency.yaml` 的 `fix` 同步。
4. **处置初值**(D12): `review_handoff.py` 的 `_initial_state()` 规则表 —— refute 不写; nit(不分相关性)→nit; 不相关→issue; 其余→fix。`_seed_disposition()` 写 `{"state","note","at","by":"script"}`; `cmd_disp` 写 `by:"agent"`; 无 `by` 的旧处置按 agent 处理。再次入账时脚本初值按新值重算, agent 处置不覆盖; 引文翻 refute 时撤销脚本初值。
5. **自查上限 30→100**(D6): `review_snapshot.SELFCHECK_LINE_LIMIT = 100`, 闸门引同一常量。
6. **去掉敏感面否决**(D6): pack 与闸门的自查规则都只看红线了; 快照仍记 `sensitive`(信息用)。
7. **复评形态合一**(D6): `--kind` 只剩 `review|rereview`(传 verify 在 argparse 层 rc=2); `brief --for` 只剩 `fix|rereview`, rereview 采用原 verify 的清单与范围句。
8. **去向判定**(D6, §04 第 2 批验收「四种情形」): `review_content.resolve_after_fix(rounds, fixed_lines, blocker_fixed, limit, blocked=)` 返回 `(selfcheck|rereview|close|rereview, 原因)`; `review_handoff.round_facts(ledger)` / `ledger_facts(root, anchor12)` 提供事实(已收轮数、最新非 void 轮的 blocker 修复数; 状态 `collected|open|none|unreadable`, 未收时轮数恒 0 供 fail-closed); `review_pack._round_facts()` 局部 import 避开循环依赖, 去向行由 `review_snapshot.selfcheck_line(info, facts)` 渲染。
9. **闸门**(§04 第 2 批验收「同步改完」): 新增规则 —— `· 轮 R` ≥ 2 且带 `· 自查 N 行` 判红(复评后收批不带自查字段), 该规则排在 blocker 规则之前; 失败文案里的「必须重派复评」改成「再评一轮 / 按去向行定去留」; `· 轮` 仍未加硬上限(评审后被改可评内容逼出的补轮不在本计划范围)。
10. **文档**: SKILL.md(7740 码点/8100)、mechanics.md、`config.toml` 六条 note、各脚本模块头同步; mechanics 里写明「100 行按 numstat 增删合计, 一行修改算 2」。

## 四、评审现状(接手后第一件事)

- 已开轮: 批键 `09cd7c231656`, 轮 `r1`, `--kind review`, 三面 `正确性,安全,测试缺口`, 派遣单 `CONTROL-MANIFEST 09cd7c231656/r1 b100eb7d6d…`(该哈希已随本地 `.review-cache/` 留在原机, 未进 git)。pack 实算 **2461 行**, 基哈希 `b1103e66bf17`。
- 交回情况: **安全面已交 4 条**(major 1、minor 3, 全文见下); 正确性面两次启动失败(一次并发拒收、一次额度), 测试缺口面一次额度失败 —— 两面都**没有**交件。
- 台账与 inbox 在 `.review-cache/findings/09cd7c231656/`(**gitignore, 不进 git**)。换机接手时这些东西不存在, 按「这一笔没评过」处理即可, 不要试图恢复台账。
- 提交时因额度耗尽, 经用户显式授权用原始 git 提交、跳过评审闸门。因此**这一笔的评审要补**: 建议在第 2 批开工前的第一轮里, 用 `review.pack --base 09cd7c231656` 显式指定基准, 把 `09cd7c231656..HEAD` 这一批(第 1 批)与第 2 批一起评, 或单独补一轮; 由接手者按当时的 `pack` 输出定, 但**必须让这 4 条安全发现进入台账并逐条裁决**。

### 安全面 4 条发现原文(从判定的 inbox 文件转录, 待 ingest)

1. **major** `review_content.py:576` —— 路径词路由被整体挂在 `is_code_or_config` 后面: 路径带标记词但扩展名不在清单里的文件从此不判敏感。实测新文件 `credentials.db` / `token.dat` / `auth.bin` 这类二进制实算 0 行, 单独成批时闸门走 0 行静默窗无 trailer 放行; 文本形态(`secrets.yaml.bak`、`passwords.csv`、`auth.log`)连 pack 都不亮敏感面。修法: 补密钥库/数据库类扩展名(pem/key/p12/pfx/jks/keystore/kdbx/db/sqlite), 并对「实算 0 行 + 路径带标记词 + 非图片媒体」保留判敏感; 补 0 行二进制标记文件无 trailer 须 rc=3 的用例。
2. **minor** `review_content.py:517` —— `added_lines` 的 git diff 只钉了 `core.quotepath=off`, 没带 `_DIFF_PINS` / `--no-color` / `--no-ext-diff` / `--no-textconv`, 也没超时; 用户全局 `diff.noprefix` / `diff.dstPrefix` / `diff.mnemonicPrefix` / `color.diff=always` 任一存在, `+++ b/` 头认不出, 新增行关键词三处同时静默失效。修法: 与 `_tracked_diff` 同一套钉子 + 超时 + 回归用例。
3. **minor** `review_content.py:552` —— 未跟踪全文扫描只按 UTF-8 解码: UTF-16LE(PowerShell 5.1 `Out-File` 默认)与含 NUL 的文本扫不到关键词, 同时被当二进制计 0 行; 不可读/超 8 MiB 截断也一律等于不敏感。修法: 探 BOM/NUL 再解码, 扫不出时的处置要在闸门里记为敏感或至少把 note 接到输出, 补用例。
4. **minor** `review_handoff.py:677` —— 跨轮重报同 (file, quote) 时新条目只记 `dup_of`, 随后被 `_seed_disposition` 落脚本初值; agent 上一轮用 disp 改成 issue/drop/nit 的发现, 复评再报一次(相关、非 nit)就变回 fix。修法: 新条目带 `dup_of` 且旧条目已有 agent 处置时继承(或不写脚本初值), 补跨轮重报不推翻 agent 裁决的用例。

**判断建议(给接手者, 不取代评审)**: 第 1、4 条是真实缺口, 建议当轮修; 第 2、3 条是环境相关潜伏失效, 修法成本低, 同样建议修。

## 五、剩下三批的规格(按代码事实改写过, 行号为侦察时点)

### 第 2 批 = 开轮命令(计划 §04 第 3 批, 一个实施者整体做)

现状入口: `review_dispatch.py` 1226 行, `cmd_dispatch` 在 656-783; 派遣单渲染 `_dispatch_text` 468-598(126 行, 大部分是文本); 台账写入 730-735; 三份基线 `_status_text`/`_cache_text`/`_manifest_text`; 新轮前置校验 `_open_round_blocker` 605-627。`review_pack.cmd_pack` 140-296(157 行)。

要做:
1. **开轮自带 pack**: `cmd_dispatch` 先跑 pack 的逻辑(作为函数 import 调用 `cmd_pack` 或抽出核心), 一个调用完成「pack + 派遣单」; 输出合并打印, 不再要 agent 先跑 `review.pack`。注意 pack 前同步与全量闸门只在本批首轮做一次(D8), 复评轮不再检查落后。
2. **人数与面由脚本定**(D3): 直接调 `review_content.dispatch_faces(total, sensitive)` 定面, 去掉 agent 手算 `--faces` 的必要(`--faces` 可保留为覆盖口); `派发 K` 写进台账供 trailer 用。
3. **取消开工自检**(D10): 派遣单删掉 pre 命令行与自检段; `cmd_verify_pre` 退役(或保留命令但派遣单不再引用); **同一批**让 `cmd_verify_post` / `cmd_finalize` / `counts` 不再因缺 `pre-<face>.txt` 判 void(两件事必须同批落地, 否则这一批自己的评审每轮都被作废)。`verify` 子命令整体退役后, 收尾复核并入收轮命令(第 3 批)。
4. **哈希另存**(D5): dispatch 把 control-manifest sha256 写进 `control/`(显式跳过它自己, 否则清单哈希自咬), 收轮命令缺省读它; 外部锚只在开轮输出里打印一次作备份。
5. **自动带上轮清单**: `--kind rereview` 时直接调 `review_handoff` 的 brief 逻辑(注意 import 方向: handoff 已 import pack, dispatch 可以 import 两者)。
6. **派遣单改造**(D16): 加「阅读范围」段(读哪些文件、读多少、不读什么); 加加固类约定(加固类建议标为相关、严重度不低于 minor、不受「只报本次改动引入的问题」限制); 删自检段; 保留不报清单/findings schema/inbox 路径。
7. **修复后的去向**(D7): 开轮命令在「有上一轮且工作区有修复」时, 用 `ledger_facts` + `resolve_after_fix` 判去向: selfcheck → 直接打印 trailer(带 `· 自查 N 行`); rereview → 开复评轮; close → 打印 trailer(不带自查, 带复评后修复行数); 复评后又修 blocker → 再开一轮。**trailer 生成器做在这里**(`review_handoff` 或 `review_content` 里一个函数), 第 3 批复用。
8. **接缝旗标**(D13): 收口批开轮加旗标(如 `--seam`), 派遣单加接缝终审段(只看跨批接缝: 接口/数据结构漂移、同一机制两套、测试面遗漏、偏离计划; 不重评已评代码)。
9. **闸门认新字段**: 若 trailer 新增「复评后修 N 行」, `check_review_trace.py` 要加对应正则(信息字段, 不判红); 若删「分面」/改「齐平」语义, 同步删/改对应正则与测试。
10. 风险表要求: 动手前列出开工自检、探针、哈希的全部依赖点(侦察已给: pre 证据读取 `cmd_verify_post` 1124 前、`_pre_evidence` 814-836、`_status_delta` 923、`_cache_delta` 954; 三态探针 `_probe` 215-238 用于 pre STOP / post anomaly; 哈希 `_manifest_text` 371-395)。越界写、对象变更(HEAD 变)、没交件三类的现有用例必须继续判红。

### 第 3 批 = 收轮命令与留痕(计划 §04 第 4 批, 一个实施者整体做)

现状入口: `cmd_finalize` 1153-1185(28 行, 串 post→ingest→counts); `cmd_verify_post` 967-1122; `cmd_ingest` 551-730; `cmd_counts` 891-946。

要做:
1. 收轮命令 = 现在的 finalize 扩成: 读另存哈希(缺省) → 收尾复核 → 收件校验 → 打印发现清单与初值处置 → **全部闭合时直接打印 trailer**(用第 2 批的生成器, 现算落后笔数, 复评后收批再带复评后修复行数)。
2. **只有两种结果**: 通过 / 作废重派(作废行写明下一步)。没交件、对象变了(HEAD 变/可评面指纹变)、越界写三类都落作废。注意: **现状根本没有「没交件」的检测**, 要新写(检查每个面是否交了 `findings-<face>.json`, 缺即作废)。
3. **可重入**: 重跑不重置已改的处置(已由 `by` 标记保证, 第 1 批已实测 post→ingest→disp→再 post 通过); 改过处置再跑一次得最终 trailer。
4. **留痕**(D14): trailer 删 `分面` 字段; `齐平` 换成实测落后笔数(信息字段, 由打印 trailer 的命令现算 —— 本地分支无远端时要能优雅给 0/不可核实); 另带复评后修复行数(信息字段); 闸门对应正则同步。
5. 已通过的轮次再跑 post 有幂等短路(不重查树), 收轮可重入时要想清楚「改处置与重跑之间的树变化」是否要管(建议: 不管, 与现有信任模型一致, 但要在模块头写明)。

### 第 4 批 = 规程改写 + 收尾(计划 §04 第 5、6 批, 建议拆两个实施者)

4a 规程: SKILL.md 写成一条直线(开轮→收轮→修完再跑开轮); 降级自查(现 ⑧)移到 `references/` 单独文件; 规则只写一处(见下方重复表); 相关性定义写明「加固类建议属于本批范围」(用户裁定, 不给黄金法则 6 写例外); 命令分级只留开轮/收轮为一级, 其余降二级(tier=2)。
约束: 评审包命令 id 钉死 11 个(`ConfigTomlTest`), 不新增 id; 一级 `when` ≤80 字符; SKILL 8100 码点; config.toml 禁 emoji/图形符号; `doc.drift` 会扫 `.agents/skills/**/*.md`(命令骨架必须带 `commands run <id>`)。

4b 收尾: 收编 issue `26-12-06-2357` 翻 Done(推进 `wrap-up` 步即级联); 坑档更新(新增「复评封顶后重报同引文」类; 复发已记的用 `kb.pit recur`); 约定文档回写(清单见第六节); 观察口径写进 task 档案。

## 六、回写清单(第 4 批用, 侦察已定位)

必须改: `.agents/skills/memory-bank/SKILL.md:49`(评审流程一句话); `.commands/review/config.toml` 的 `:3,:9,:15,:22,:28,:46,:54,:60,:67`(步骤号与旧描述); 脚本里引用 ①②③ 节号的注释(`check_review_trace.py:4,69,401,428,476,479`、`review_pack.py:3,261,364,387`、`review_handoff.py:361,479,725`、`review_snapshot.py:1` —— 直线化后这些节号失效); `.commands/my-commit-flow/ship/config.toml:30`(`ship.gate` 的 when 说「sync 后 pack 前必跑」, 批首一次后已过时); `memory-bank/testing/guards.md:55-56`(「当前 32」一级命令、「最长 73」); `.commands/my-commit-flow/references/pipeline.md:230-241,289`。
检查: `memory-bank/conventions/process.md:21` 与 `.github/instructions/ai-lib.md:7` 的「自检锚取任务提示给的 head」(自检取消后失效, 这条规则是多处重复的, 改要一次改全); `commit.py:96-99` 引用「SENSITIVE_PATH_MARKERS 双抄先例」的注释(先例已不存在)。
历史件不动: `HANDOFF-*.md`、`memory-bank/testing/review-integrity-retro.md`、`references/lane.md`(D17 lane 保留)。

## 七、环境与纪律(踩过的坑, 直接照做)

- **并发上限**: 新版套餐下同时起 3 个子智能体必被拒(「进行中的请求过多」), 稳定值是 2。评审三面要串行补位, 或降到 2 面一轮。
- **额度会中断子智能体**: 中断后改动通常已在盘上, 用 `SendMessage` 唤醒同一个子智能体让它 `git status` + 读现状续跑; 同一任务非正常失败 3 次就停手等人工。
- **裸 `python` 不在 PATH**: 临时脚本用 `.venv/Scripts/python.exe`, 临时文件放 `tempfile.gettempdir()`, 不往仓库留; Windows 上 Python 写不了 Git Bash 的 `/tmp`。
- **坑档指针清单会因行号漂移判红**: `memory-bank/reports/data-pitfall-unresolved-refs.jsonl` 是派生件, 不许手改; 改过 `test_review_pkg.py` 等被引用文件后, 用 `pitfall_migrate._write_unresolved_refs` 按 `tests/unit/test_kb_pit_migrate.py` 同一口径重生成(它自己给了 `_real_files_without_git` 替身)。
- **`test.pkg.scoped` 不带文件清单不跑**: 手工跑要 `-- <改动文件...>`。
- **沙箱**: 所有测试面走非沙箱 shell。
- **yapf**: `dev.fmt` 只管 `src/*` 与 `tests/*`; 评审脚本不在范围, 跑了会重排无关行, 不要跑。
- **ASCII**: `.py`/`.toml` 禁 emoji 与图形符号(①②❌✓⚠), `.md` 可用; 增量检查 `test.ascii -- <文件>`。
- **禁读** `.agents/skills/` 下的代码(SKILL.md 与 references 除外)。
- **红线**: 不碰 `config.yml` 与 `auto-qb-data/`; 不 `taskkill`; 不派生子智能体(客户端不支持嵌套)。
- 中文文本不要用 `cut -c`(会切断多字节字符导致整段输出乱码)。
- 记账: 每批完成 `commands run kb.step -- code-review-flow-slim <step> done --evidence "..."`, 收批 `kb.wrap -- --topic code-review-flow-slim --did "..."`; task 六步: `constants-defaults`(done)、`fix-loop`(done)、`open-round`、`close-round-trace`、`skill-rewrite`、`wrap-up`。

## 八、用户本轮的四项拍板(均优先于计划 §05 的暂定建议)

1. **D11 去掉 `state`**(计划 §05 建议保留, 用户选去掉) —— 已按去掉落地。
2. **D7 确认按计划**: 修完再跑一次开轮命令, 由它判去向并打印 trailer。
3. **D14 齐平字段换成实测落后笔数**(不是直接删)。
4. **收尾时 rebase 到最新 develop 并快进本地 develop, 不推送**, 等提交指令。

另有一条口径: **400 行不是硬上限, 不要为了压行数硬切批次或砍测试**。批次按工作性质分, 不按行数切。

## 九、接手后的建议顺序

1. 读计划 §03/§04/§06 与本文第三、四节; 看一眼 `git log -1 --stat` 确认状态。
2. 补审第 1 批: 开轮(`review.pack --base 09cd7c231656` 或直接按上文建议把第 1 批并入第 2 批第一轮), 把第四节 4 条安全发现 ingest 并裁决; 建议一并修掉第 1、4 条。
3. 做第 2 批(开轮命令), 一次评审收批后 `ship.commit --no-push`。
4. 做第 3 批(收轮命令与留痕), 同上。
5. 做第 4a(规程)/ 4b(收尾), 同上。
6. 全部完成后 rebase 到最新 develop, 快进本地 develop 不推送, 报告并等提交指令。

## 十、已知遗留(不是本计划范围, 别顺手改)

- `memory-bank/testing/flaky-ledger.md` 8,004 > 8,000 字符(cap 旧债, 需另开会话清理; 提交不拦)。
- `memory-bank/HANDOFF-commands-surface-slim.md` 与 `memory-bank/SKILL.md:15`、`.my-commit-flow.toml:16` 指向的 `pitfalls/_index.md` 已不存在(历史件与索引指针)。
- `.review-cache/` 是 clone 本地缓存, 不进 git; 换 clone 接手时评审台账为空, 属正常。
