---
name: memory-bank
description: 'Memory Bank 会话协议与知识库维护。USE FOR: 会话开始/收尾、更新知识库/回写文档、任务立档(tasks/)、active-context/pitfalls/testing 维护; 用户说"更新 memory bank"/"更新知识库"/"记一下这个任务"/"收尾"/"做到哪了"/"立档"时。DO NOT USE FOR: 单纯写代码或回答技术问题(那只需按 AGENTS.md 路由读主题文档)。'
user-invocable: true
---

# Memory Bank 会话协议

知识库在 `memory-bank/`, 统一入口是根 `AGENTS.md`。本 skill 只管**会话的两个端点**(开始/收尾)与**任务立档**; 领域知识(架构/规则/配置/约定…)由 `memory-bank/` 主题文档承担, 不要写进本 skill。

## 外部依赖与解释器

通用单元中只有本 skill 依赖第三方库: `pyyaml==6.0.3`(6 个脚本 `import yaml`)与 `ruamel.yaml==0.19.1`(`scripts/pitfall_tags.py`); 其余脚本纯 stdlib, 由 `config/purity.toml` 的 `third_party = ["yaml", "ruamel"]` 钉住。解释器取 `<python>` = 当前解释器 `sys.executable`, 与 `script =` 型任务同源; 引擎由 wrapper 经 `uv run` 启动、环境已同步。钉版与不经引擎直跑脚本的口径见 [references/PORTING.md](references/PORTING.md)「第三方依赖与钉版」。

## 会话开始(5 步)

1. **同步分支 = 每会话一次(硬性, 无豁免 —— 首轮必跑, 问答/只读分析轮次同样)**: `commands run my-commit-flow.sync`。**判据**: 成功结果行 `已同步 / 同步成功 <hash>` 二选一贴进回复兼作本会话标记(两种成功行都算, 落后/分叉改写 HEAD 时输出的是「同步成功」) —— 本会话对话历史已有任一成功行则跳过、新会话无则跑、拿不准再跑(sync 幂等); 失败不算标记, 照失败行处置重跑。结果行形态、失败处置与子代理豁免见 `AGENTS.md`「会话协议」(开始①); Git 环境约束见 `AGENTS.md`「环境硬约束:Git操作」; 完整步骤见 [my-commit-flow 包](../../../.commands/my-commit-flow/README.md)。**只读轮次遇同步失败不自作主张 stash**(那是写操作) —— 贴失败行并停下。
2. 看会话滚动状态: `commands run kb.active` —— **纯命令现算时间流**(task 行显示 key 与绑定 issue slug; 任何模式零写入);「下一步」与定案口径走 `memory-bank/README.md` 细路由。
3. 按任务深入主题文档 —— **路由单点是 `memory-bank/README.md` 细路由表**(根 `AGENTS.md` 只做粗路由); 动代码前 `commands run kb.find <类> "<现象句>"` 扫坑档(坑档索引已退役: 原 `_index.md` 生成物已删, 条目 yaml 是唯一权威)。
4. 判断任务是否**已有 tasks/ 档案**: 按制品寻址取唯一 task; 同 topic 多份列候选, 不按 topic 猜。有 → 读该档案续作并按"子任务状态表"推进; 无 → 用 `kb.new` 建档案(阈值只决定开不开带步骤的专题: 命中开专题, 未命中建最小 task; 任何改动都要挂 task 档案并 `kb.wrap`, 见下方「立档阈值」)。
5. **建件前先取时**: 带日期的文件(切片/档案/计划/报告/issue)时间戳一律取自 `commands run kb.time`, **禁用上下文里的日期与手工推算** —— 见「时间口径与取时」。`kb.new`/`kb.wrap` 的件时间戳由命令派生, 本步针对手写件。

## 时间口径与取时

KB 内**任何日期**只有一个来源: `commands run kb.time` —— UTC+8 钉死, 与机器时区无关; **禁用模型上下文里的日期与手工推算**。

| 字段 | 形态 | 取法 |
|---|---|---|
| 文件名前缀 (切片 / 计划 / 报告 / issue) | `YY-MM-DD-HHMM` | `commands run kb.time stamp` |
| 文件名前缀 (任务档案) | `YY-MM-DD-HHMM` | `commands run kb.time stamp`（存量取 git 首次提交时分） |
| `**Added:**` / `**Updated:**` | `YYYY-MM-DD HH:MM` | `commands run kb.time time` |
| `> 最后活动:` | `YYYY-MM-DD HH:MM` | `commands run kb.time time` |
| HTML `doc-added` / `doc-updated` | `YY-MM-DD-HHMM` | `commands run kb.time stamp` |
| 正文日期 | `YYYY-MM-DD` / `YYYY-MM-DD HH:MM` | `commands run kb.time date` / `time` |

- **守卫**: `commands run kb.time -- check`(挂 `kb.check` 与提交闸门); 判据见 [timekit.py](scripts/timekit.py) docstring。

## 立档阈值(可判定: 命中 → 单开带步骤的专题 task/计划)

| # | 条件 |
|---|---|
| 1 | 任务跨越 ≥2 次会话(上下文重置后仍需继续) |
| 2 | 单会话用户指令 ≥5 轮, 或改动 ≥3 个源文件 |
| 3 | 出现"计划/方案/波次/第 N 轮/后续阶段"等长周期表述 |
| 4 | 已产出或需要产出计划文档/报告(`memory-bank/plans/` · `reports/` 的 HTML 制品) |

阈值命中**不得跳过**单开专题 task/计划 —— 不可判定的「大任务」措辞 = 没有阈值 = 不按专题建档。**阈值只判「建多深」,不判「建不建」**: 任何改动(含单文件小修、错字、单轮问答、纯答疑)提交前都必须挂到 task 机器档案并补一条记账事件(提交闸门 D15/D17-D20 硬拦; 见「收尾 DoD」); 未命中阈值只是不**单开**带步骤的专题 task, 就近复用现有 task 并 `kb.wrap` 即可, 不存在「不建档」的通道。最近改动由 `kb.active` 现算, 零写入。

## 收尾 DoD(缺一不可)

> **由「提交」触发时**: 直接按下面各步回写 —— 与远端的合流由 `ship.commit` **提交后 rebase** 完成(单点: my-commit-flow [pipeline.md](../../../.commands/my-commit-flow/references/pipeline.md))。回写件是全体 clone 的最热写点, **随主提交一并暂存**, 不推完再补一笔。

0. **分批评审(每批都做)**: 每批改动收尾前按 [code-review skill](../code-review/SKILL.md)「何时评」节 —— **只要有修改就 DoD**(代码/文档/记账/生成物, **无记账豁免**; Review-Skip 已退役) —— 开轮(`commands run review.dispatch`)派**只读**子代理 → 收轮(`commands run review.finalize`)过引文校验与裁决 → **blocker 必修完**才可提交; 不相关发现按 create-issue 入池, 提交信息写 `Review:` trailer(提交闸门强制)。收口那次改做**接缝终审**(只看跨批接缝); 修完再跑开轮判去向。
1. **task 机器区记账(机械面走命令)**: `commands run kb.wrap -- --topic <slug> --did "一句话"` —— 地址也可由 --key/--issue/--plan 显式给出, 多份命中 rc=1 列候选零写入；只追加 bookkeeping 事件 + 重算 checksum, **不建/不抬 active-context 切片、不改存量 .md**(冻结只读); 最近改动看 `commands run kb.active`(纯命令现算, 零写入)。`--archive <档案 Topics 键>` 仅作 topic 兜底键; 存量切片体例见 [references/kb-structure.md](references/kb-structure.md)。
2. **tasks/**: 命中阈值 → `commands run kb.new plan/issue` 默认独立建档(issue key=slug; plan key=topic; plan `--issues` 才收编全 open 的 provisional 占位; `--steps` 定义步骤, 显式豁免用 `--no-task "理由"`)或 `kb.new task` 单建; 新档 `.yaml`, 存量 `.md` 冻结只读。续作或补步用 `commands run kb.step -- <address> <step-id> <state>` 写步骤并自动级联状态(首步启动翻 In Progress, 全 done + 证据且无 hold 翻 Done), 建档时未定义步骤(steps 为空)或需补步的 task 用 `--define` 旗标显式登记(终态 Done/Dropped 拒登记, 计划 26-12-12-0713), agent 不再手工认领/翻进度; 存量 `.md` 的 `Summary` 等判断面仍人工精修(见「任务档案规范」), 新 `.yaml` 只按 task_yaml schema 写机器字段, 别塞 `Summary`。
3. **事实回写**: 代码事实变更 → 回写对应 `memory-bank/` 主题文档与根 `README.md`; 测试基线数字**只写** `testing/baselines/` 下的新切片(最新一条 = 单点事实源), 命名/体例/逐位对比与守卫口径全在 [testing/baseline.md](../../../memory-bank/testing/baseline.md)。
4. **闸门**: 跑 `commands run test.full`; 真跑 full 的批次由 `ship.commit` 自动生成基线切片并随该笔提交暂存 —— **agent 不得手建切片**(`kb.new baseline` 已下线, 无 `--total` 逃生口; 口径见 [testing/baseline.md](../../../memory-bank/testing/baseline.md))。**裸数字只进切片这一处** —— 回复里可报数字, 写进档案/切片的段落一律「全绿(见 kb.baseline)」这类引用措辞; 建档任务的切片补一行 `**Refs:** <档案路径>`(认领链, 见「任务档案规范」)。
   - **真机自检**: 完工功能按 [testing/real-machine.md](../../../memory-bank/testing/real-machine.md) §00/§06 判准入(qB 真执行 / 必须碰真文件系统·进程·注册表; 观感交互归 e2e 轨) ⇒ **当轮 agent 自跑真机验收**(`real.guard` → `real.run` / `dev.webui`+浏览器自动化 / `dev.run` 指向测试 qB —— 四实例本机免token), 没做的须在档案明示理由(环境不可用/纯桩可验/记 BLOCKED)。真机**不挂自动闸门**。
5. **收录命令**: 遇到**反复要跑/难拼/有"看起来正常但不生效"写法**的命令 → 自己 `add` 进 `.commands/` 对应包, 别在文档里抄(手抄会被 `commands run commands.drift` 判红)。判据见 [commands skill](../commands/SKILL.md)「收录协议」。
6. **新坑**: 非显然的失败/陷阱 → `commands run kb.new pitfall <slug> --class <类目> --title ".." --triggers "词, 词"` 建骨架(参数形态见 [doc-forms.md](../../../memory-bank/conventions/doc-forms.md)「创建/更新方式」); 内容编辑器直改 yaml —— `pitfalls/_data/<类目>/<id>.yaml` 唯一权威, 字段表见 [pitfall-store.md](references/pitfall-store.md), 生命周期与命令面见 [pitfall-lifecycle.md](references/pitfall-lifecycle.md); 类目枚举与一行简介**单点在** `<skill>/config/project.toml [pitfalls]`(`classes` / `scopes`), 缺失回落内置 7 类并提示, 没有合适的类**只改配置扩枚举**(不触脚本、不做 alias/迁移)。
   - **复发闭环**: 踩到**已记的坑** → `commands run kb.pit recur <id> --why "..."` 追加 recurrence_log(**为什么没命中** 写进 `--why`: 路由没到/文件没读/读了没照做), 把它变成**可排序的数字**, 作为「下沉为守阵」的优先级依据。
   - **拆文档也算入库动作**: 写进 `memory-bank` 前先看目标文件的 cap(见下方 cap 表); 超了按触顶固定动作处置(**禁止压文案**)。
7. **cap 债务转告**: 提交输出出现 `[债务]` 行 → **在回复里提醒用户「文档数字已超标, 需另开新会话清理」**, 并**不在本会话动手改**(返工留在原处; 债务清单现算不转抄); `AGENTS.md` 例外(硬规定, 超限当场削薄)。口径见下方 cap 分级的债务制。

## 回写措辞: 禁时点相对的状态断言

回写件(tasks 档案; 存量切片冻结只读)**不写「待提交」这类断言** —— 它必然在提交后过期, 回写件又**随主提交一并暂存**; 自指不可能的推导与实证见 [kb-structure.md](references/kb-structure.md)。

| | 写法 |
|---|---|
| 禁 | `待提交` · `未提交`(作状态用) · `等用户「提交」指令` · `等显式指令` · `**未 commit**` |
| 用 | **时不变措辞**「随本专题入库」(提交前=将要, 提交后=已); 或**直接省去** —— git 状态自证, 需要时 `git log --grep <专题键>` 找回 |

- **豁免① 带日期前缀的行**: 流水条目自带时点、不会过期, 改写反而是篡改日志 (存量按此保留)。
- **豁免② 行内 `<!-- wording:allow -->`**: 引述他人原文等一次性场景。
- **豁免③ `未提交` + 名词** (`未提交改动` / `未提交的工作树`): 这是**树态描述**, 不是状态断言。
- **机检**: `commands run kb.check` 含 `check_wording.py --check`(扫描面 `tasks/` + `active-context/`; 守阵 `tests/test_memory_bank_*.py` 四分)。**baselines 不在扫描面**(冻结快照, 其「未提交」是解释数字差异的元数据)。**裸测试数字**(`2772 passed` 这类)同样只进 `testing/baselines/` 最新切片一处, KB 正文不写; 切片正文只写自己的 TOTAL。判据族 B、`--count-numbers` / `--list-numbers` 与豁免清单见 [testing/baseline.md](../../../memory-bank/testing/baseline.md)。

## 任务档案规范

- 路径 `memory-bank/tasks/YY-MM-DD-HHMM-<slug>.md` —— **4 位到分** (26-12-03 D2); 存量时分取 git 首次提交时间 (`--follow`, 无提交回落 `0000`), 新建取 `commands run kb.time stamp`; 日期取 `Added:`/`Started:`, 不是修改日。
- `<slug>` 由**专题**决定, 不由序号决定: `<领域>-<专题>`; 领域枚举**单点在** `<skill>/config/project.toml` 的 `[domains]`(不足先扩枚举)。
- **立档第一步是查重, 不是取号**: 本 clone `ls memory-bank/tasks/` **且**跨工作区查重, 范围**单点在** `<skill>/config/project.toml` 的 `[siblings] tasks_dirs`(空 = 单 clone), 按 **slug 部分**比对(忽略日期前缀); 命中同名 → **追加不新建**; task key 全局唯一, 撞车 rc=1。
- **slug 禁止出现**: 轮次(`round9`/`r10`)、日期、会话序号、编号、分支名 —— 轮次属于档案内"子任务状态表"的一行。**同专题重复由 `kb.new task` 按 slug 查重拦住** (D9, 忽略日期时间), 手工重复 key 由 `kb.state --check` 判红。
- 必备章节: `# <文件名> — 名称`、状态行(`Status`/`Added`/`Updated`/`Summary`)、`## 原始请求`、`## 思考过程与决策`、`## 实现计划`、`## 子任务状态表`、`## 进度日志`。
- **`**Status:**` 只能取这 4 个英文词**: `In Progress`/`Open`/`Done`/`Dropped` —— 守卫按词表正则校验, 写成中文「完成」或加前缀(`✅ 完成`)会被判**非法状态行**。旧词映射见 [doc-forms 约定](../../../memory-bank/conventions/doc-forms.md)(`Pending`→Open · `Completed`→Done · `Abandoned`→Dropped)。
- `**Summary:**` 一行摘要, 全文留档案(消费面 = `kb.nav` 台账与 grep)。
- 引用他件写 `**Refs:**` 行: 值 = **仓库根相对路径**, **多目标一律英文逗号、全写一行** (`·`/`、`/`;` 会被整串当成单一路径判红)。认领链**双向**: 每个被引目标都必须反向声明本档案 (HTML `doc-refs` meta / md `**Refs:** <档案路径>` 行), 单向链提交闸门判红 —— 协议单点见 [doc-forms「认领链」](../../../memory-bank/conventions/doc-forms.md)。
- 迁移期档案保留 `**Legacy-ID:** TASKnnn`, 供历史文档与对话中的旧编号回溯。
- 一个 task key 一份 task: 同 topic issue 默认各自独立, 显式认领才共享(不逐会话建文件); 新会话追加**结论与决策**; 历史流水账原文归档在该档案的 `## 历史会话纪要 (原文归档)` 段。

## cap 分级(机器单点 `_common.CAP_POLICY`; 下表是它唯一的人读镜像)

> 守卫 `test_skill_cap_table_matches_cap_policy` 钉住本表与 `CAP_POLICY` 的**数值集合与行数**一致 —— **别在别处抄第三张表**。
> **触顶处置**: 目标**刚好 ≤ cap**, **禁止压文案**; 固定动作「外迁 `attachments/` → 删除死段 → 合并邻近件」(`log` append-only, 从最老一端轮转); 细则见 [kb-structure.md](references/kb-structure.md)。
> **债务制**: 除 `AGENTS.md` 外**一律不当场改** —— 尺寸是债务, 不是提交前置条件; 债务**派生**(`commands run kb.caps` 现算, 不设手写债务表), 触发点 = 提交闸门输出, 处置见收尾 DoD「cap 债务转告」。
> **`AGENTS.md` 唯一例外**: 越过 8,000 发生 IDE 注入 `slice(0, 8000)` **截断**(尾部对模型真不可见) —— 超限即拦、**不进债务清单**; 削薄只需回到 ≤ 8,000(细节下沉, 原位留指针)。

| 角色 | 上限(字符) |
|---|---|
| `memory-bank/README.md`(手写路由) | 6,000 |
| `*/_index*.md`(自动生成, 仅 pitfalls 一族幸存) | 8,000 |
| `pitfalls/*` 条目集(扫描找一条, 比通读更贵) | 8,000 |
| 常青主题(叙述型) | 8,000 |
| 易变层(顶层件已删, 角色保留为历史占位) | 24,000 |
| `active-context/` 会话切片(per-专题) | 12,000 |
| `testing/baselines/` 基线切片(一次性快照) | 8,000 |
| 任务档案 `tasks/*.md`(仅新建; 存量整类豁免) | 8,000 |
| append-only 历史流水(`*-history.md`) | 8,000 |
| `AGENTS.md`(硬规定: IDE 注入截断, 超限即拦) | 8,000 |

存量 tasks 整类豁免(`CAP_TASK_FREEZE` 按文件名日期判, 单点 `_common.py`); 个案豁免须在文档头写明理由、由用户逐件确认; 整类豁免只认 `CAP_POLICY` / `CAP_TASK_FREEZE`。

## 结构 / 索引 / 脚本 → 见 references

拆超标文档的五步配方、三行头元数据、cap 与流水轮转、脚本清单、存量切片四条约定(冻结只读)、检索纪律(禁止整读)、扩类扩目录三处同步 —— 全在 **[references/kb-structure.md](references/kb-structure.md)**; 换项目搬运见 **[references/PORTING.md](references/PORTING.md)**。

## 反模式

- 往 active-context 存量切片里追加长纪要(已冻结只读) → 膨胀成流水账, 跨会话定位不到"任务档案在哪"。
- "跨会话的**大**任务要立档"这类不可判定措辞 = 无阈值 = 不单开专题(但仍须挂现有 task 并 `kb.wrap` 记账) (见「立档阈值」)。
- 基线数字手抄到 README/AGENTS/档案 → 必然漂移; 只写切片, 正文写「见 kb.baseline」。
- 用"全局单调序号"当档案主键(TASKnnn) → 并行 clone 各自发号必然撞号; 档案主键是 **slug**(查重忽略日期时间, D9), 时间戳只是制品文件名前缀 —— 续作写回**同一 slug 档案**。`active-context/` 切片同样带时分, 两者靠目录与主键语义区分。
- 结构类反模式(切片截断 / `_recent.md` 缓存 / clone 标记 / 长青内容 / instructions 错位 / 手改索引)见 [references/kb-structure.md](references/kb-structure.md)。
