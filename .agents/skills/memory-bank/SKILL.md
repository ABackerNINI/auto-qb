---
name: memory-bank
description: 'Memory Bank 会话协议与知识库维护。USE FOR: 会话开始/收尾、更新知识库/回写文档、任务立档(tasks/)、active-context/pitfalls/testing 维护; 用户说"更新 memory bank"/"更新知识库"/"记一下这个任务"/"收尾"/"做到哪了"/"立档"时。DO NOT USE FOR: 单纯写代码或回答技术问题(那只需按 AGENTS.md 路由读主题文档)。'
user-invocable: true
---

# Memory Bank 会话协议

知识库在 `memory-bank/`, 统一入口是根 `AGENTS.md`。本 skill 只管**会话的两个端点**(开始/收尾)与**任务立档**; 领域知识(架构/规则/配置/约定…)由 `memory-bank/` 主题文档承担, 不要写进本 skill。

## 会话开始(5 步)

1. **先同步分支(硬性, 无豁免 —— 问答/只读分析轮次也必须先同步)**: `commands run my-commit-flow.sync`。结果行形态、失败处置与子代理豁免(只读评审豁免 · 可写子代理不豁免)的单点在 `AGENTS.md`「会话协议」(开始①); Git 环境约束(多 clone、rebase 解禁、ref 三处核对)的单点在 `AGENTS.md`「环境硬约束:Git操作」; 完整步骤见 [my-commit-flow 包](../../../.commands/my-commit-flow/README.md)。**只读轮次遇同步失败不自作主张 stash**(那是写操作) —— 贴失败行并停下, 不在陈旧基线上作答。
2. 看会话滚动状态: `commands run kb.active` —— **纯命令扫描现算时间流**(task YAML 事件/状态含 Done + plan/issue 状态戳 + 冻结存量切片), task 行显示 key 与绑定 issue slug, topic 只做视图; 按时间倒序, 任何模式零写入; 「下一步」与定案口径走 `memory-bank/README.md` 细路由, 别在这里找。
3. 按任务深入主题文档 —— **路由单点是 `memory-bank/README.md` 细路由表**(根 `AGENTS.md` 只做粗路由); 动代码前必读 `pitfalls/_index.md`(全库唯一幸存索引)。
4. 判断任务是否**已有 tasks/ 档案**: 按制品寻址取唯一 task; 同 topic 多份列候选, 不按 topic 猜。有 → 读该档案续作并按"子任务状态表"推进; 无 → 按下方阈值决定是否立档。
5. **建件前先取时**: 任何带日期的文件(切片/档案/计划/报告/issue)的时间戳一律取自 `commands run kb.time`, **禁用上下文里的日期与手工推算** —— 见下方「时间口径与取时」。(走 `kb.new`/`kb.wrap` 的件时间戳由命令派生, 本步针对手写件。)

## 时间口径与取时

KB 内**任何日期**只有一个来源: `commands run kb.time` —— UTC+8 钉死, 与机器时区无关; **禁用模型上下文里的日期与手工推算**(过去日期的错值守卫兜不住, 只能靠这条流程规避)。

| 字段 | 形态 | 取法 |
|---|---|---|
| 文件名前缀 (切片 / 计划 / 报告 / issue) | `YY-MM-DD-HHMM` | `commands run kb.time stamp` |
| 文件名前缀 (任务档案) | `YY-MM-DD-HHMM` | `commands run kb.time stamp`（存量取 git 首次提交时分） |
| `**Added:**` / `**Updated:**` | `YYYY-MM-DD HH:MM` | `commands run kb.time time` |
| `> 最后活动:` | `YYYY-MM-DD HH:MM` | `commands run kb.time time` |
| HTML `doc-added` / `doc-updated` | `YY-MM-DD-HHMM` | `commands run kb.time stamp` |
| 正文日期 | `YYYY-MM-DD` / `YYYY-MM-DD HH:MM` | `commands run kb.time date` / `time` |

- **守卫**: `commands run kb.time -- check`(挂 `kb.check` 与提交闸门); 违规族、正文不查未来、`<!-- time:allow -->` 豁免等判据见 [timekit.py](scripts/timekit.py) docstring。

## 立档阈值(可判定: 满足任一条**必须**立档)

| # | 条件 |
|---|---|
| 1 | 任务跨越 ≥2 次会话(上下文重置后仍需继续) |
| 2 | 单会话用户指令 ≥5 轮, 或改动 ≥3 个源文件 |
| 3 | 出现"计划/方案/波次/第 N 轮/后续阶段"等长周期表述 |
| 4 | 已产出或需要产出计划文档/报告(`memory-bank/plans/` · `reports/` 的 HTML 制品) |

阈值命中**不得跳过** —— 不可判定的「大任务」措辞 = 没有阈值 = 不执行, 硬阈值才能按表走。不立档(不建新切片; 最近改动由 `kb.active` 现算, 零写入): 单文件小修、错字、单轮问答、纯答疑。

## 收尾 DoD(缺一不可)

> **由「提交」触发时**: 直接按下面各步回写 —— 与远端的合流由 `ship.commit` **提交后 rebase** 完成(各 `_index` 撞车由生成物自动化解兜底, 手写件冲突才停下要人; 单点: my-commit-flow [pipeline.md](../../../.commands/my-commit-flow/references/pipeline.md))。回写件是全体 clone 的最热写点, **随主提交一并暂存**, 不推完再补一笔。

0. **分批评审(每批都做)**: 每批改动收尾前按 [code-review skill](../code-review/SKILL.md) ① —— **只要有修改就 DoD**(代码/文档/记账/生成物, **无记账豁免**; Review-Skip 已退役, 无免评通道) —— 派**只读**子代理(派遣三件套照抄其 ④)→ 发现过 `commands run review.check` 引文校验 → **blocker 必修完**才可提交; 相关发现当场修, 不相关按 create-issue 入池, 结论进进度日志, 提交信息按其 ⑦ 写 `Review:` trailer(提交闸门强制)。任务收口那次改做**接缝终审**(只看跨批接缝, 不重评已评过的代码); 修复增量照其 ⑤ 的扳机走复评循环。
1. **task 机器区记账(机械面走命令)**: `commands run kb.wrap -- --topic <slug> --did "一句话"` —— 地址也可由 --key/--issue/--plan 显式给出，多份命中 rc=1 列候选零写入；只给寻址到的 task 追加 bookkeeping 事件 + 重算 checksum, **不建/不抬 active-context 切片、不改存量 .md**(存量冻结只读); 最近改动看 `commands run kb.active`(纯命令现算, 零写入)。`--archive <档案 Topics 键>` 仅作 topic 兜底键, 别为此改档案 Topics; 存量切片体例见 [references/kb-structure.md](references/kb-structure.md)。
2. **tasks/**: 命中阈值 → `commands run kb.new plan/issue` 默认独立建档(issue key=slug; plan key=topic; plan `--issues` 才收编全 open 的 provisional 占位; `--steps` 定义步骤, 显式豁免用 `--no-task "理由"`)或 `kb.new task` 单建; 新档 `.yaml`, 存量 `.md` 冻结只读。续作用 `commands run kb.step -- <address> <step-id> <state>` 写步骤并自动级联状态(首步启动翻 In Progress, 全 done + 证据且无 hold 翻 Done), agent 不再手工认领/翻进度; 存量 `.md` 的 `Summary` 等判断面仍人工精修(体例见下方「任务档案规范」), 新 `.yaml` 只按 task_yaml schema 写机器字段, 别塞 `Summary`。
3. **事实回写**: 代码事实变更 → 回写对应 `memory-bank/` 主题文档与根 `README.md`; 测试基线数字**只写** `testing/baselines/` 下的新切片(最新一条 = 单点事实源), 命名/体例/逐位对比与守卫口径全在 [testing/baseline.md](../../../memory-bank/testing/baseline.md)。
4. **闸门**: 跑 `commands run test.full -- --reason "闸门全量复核"`; 真跑 full 的批次由提交链 `ship.commit` 从 `.test-reports/last.json` 自动生成基线切片并随该笔提交暂存 —— **agent 不得手建切片**(`kb.new baseline` 已下线, 无 `--total` 逃生口; 口径见 [testing/baseline.md](../../../memory-bank/testing/baseline.md))。**裸数字只进切片这一处** —— 回复里可报数字, 写进档案/切片的段落一律「全绿(见 kb.baseline)」这类引用措辞; 建档任务的切片补一行 `**Refs:** <档案路径>`(认领链, 见「任务档案规范」)。
   - **真机自检**: 完工功能落入真机轨两类准入(qB 真执行才成立 / 必须碰真文件系统·进程·注册表; 观感交互归 e2e 轨, 仅桩数据失真足以改变结论才进, 按失真理由) ⇒ **当轮 agent 自跑真机验收**(`real.guard` → `real.run` / `dev.webui`+浏览器自动化 / `dev.run` 指向测试 qB —— 四实例本机免token; 判据与两种触发形态见 `testing/real-machine.md` §00/§06), 没做的须在档案明示理由(环境不可用/纯桩可验/记 BLOCKED)。真机**不挂自动闸门**。
5. **收录命令**: 遇到**反复要跑/难拼/有"看起来正常但不生效"写法**的命令 → 自己 `add` 进 `.commands/` 的对应包, 别在文档里抄(手抄会被 `commands run doc.drift` 判红)。判据见 [commands skill](../commands/SKILL.md)「收录协议」。
6. **新坑**: 非显然的失败/陷阱 → `commands run kb.new pitfall <slug> --class <7 类之一> --title ".." --triggers "词, 词"` 建骨架(按动作选类, 头部/命名派生面零手写; 参数形态单点见 [doc-forms.md](../../../memory-bank/conventions/doc-forms.md)「创建/更新方式」); 条目内容(trigger/diagnose/fix/guard)编辑器直改 yaml —— `pitfalls/_data/<7 类>/<id>.yaml` 唯一权威, 字段表见 [pitfall-store.md](references/pitfall-store.md), 生命周期与命令面见 [pitfall-lifecycle.md](references/pitfall-lifecycle.md); 没有合适的类**先扩枚举**。
   - **复发闭环**: 踩到**已记的坑** → `commands run kb.pit recur <id> --why "..."` 追加 recurrence_log(**为什么没命中** 写进 `--why`: 路由没到/文件没读/读了没照做)。反复重踩于是变成**可排序的数字**, 也是「下沉为守阵」的优先级依据。
   - **拆文档也算入库动作**: 写进 `memory-bank` 前先看目标文件的 cap(见下方 cap 表); 超了按触顶固定动作处置(**禁止压文案**)。
7. **cap 债务转告**: 提交输出出现 `[债务]` 行 → **在回复里提醒用户「文档数字已超标, 需另开新会话清理」**, 并**不在本会话动手改**(返工留在原处; 债务清单现算不转抄); `AGENTS.md` 例外(硬规定, 超限当场削薄)。口径见下方 cap 分级的债务制。

## 回写措辞: 禁时点相对的状态断言

回写件(tasks 档案; 存量切片冻结只读)**不写「待提交」这类断言** —— 它必然在提交后过期(提交 hash 由 tree+parent+时间戳共同决定, 写进文件就改变 tree, 自指不可能; 「收尾回扫修正」兜底已由审计 `reports/26-09-27-1547` 实证失败)。而回写件**随主提交一并暂存**, 那句断言写在 hash 逻辑上尚不存在的时点。

| | 写法 |
|---|---|
| 禁 | `待提交` · `未提交`(作状态用) · `等用户「提交」指令` · `等显式指令` · `**未 commit**` |
| 用 | **时不变措辞**「随本专题入库」(提交前=将要, 提交后=已); 或**直接省去** —— git 状态自证, hash 需要时 `git log --grep <专题键>` 找回 (与坑档 `kb.pit show commit-hash-refs-kb-feature-hash` 同旨: 写入时优选会存活的引用) |

- **豁免① 带日期前缀的行**: 流水条目自带时点、不会过期, 改写反而是篡改日志 (存量按此保留)。
- **豁免② 行内 `<!-- wording:allow -->`**: 引述他人原文等一次性场景。
- **豁免③ `未提交` + 名词** (`未提交改动` / `未提交的工作树`): 这是**树态描述**, 不是状态断言。
- **机检**: `commands run kb.check` 含 `check_wording.py --check` (扫描面 = `tasks/` + `active-context/`); 守阵 `tests/test_memory_bank_*.py`(四分)。**baselines 不在扫描面** —— 出厂即冻结的测量快照, 其「未提交」描述「这条基线测在哪棵树上」, 是解释数字差异的必需元数据, 不是会过期的状态断言。

## 手抄测试数字: 只留切片一处

KB 正文 (`tasks/` + `active-context/`) 不写裸测试数字(`2772 passed` 这类) —— 数字的唯一权威是 `testing/baselines/` 最新切片; 切片正文也只写自己的 TOTAL。口径、存量冻结(只拦新增)与机检(`check_wording.py` 判据族 B)见 [testing/baseline.md](../../../memory-bank/testing/baseline.md); 现算 `--count-numbers`, 全量清单 `--list-numbers`; 豁免 = 带日期前缀的行 · 代码/围栏 · `<!-- wording:allow -->`。

## 任务档案规范

- 路径 `memory-bank/tasks/YY-MM-DD-HHMM-<slug>.md` —— **4 位到分** (26-12-03 D2); 存量时分取 git 首次提交时间 (`--follow`, 无提交回落 `0000`), 新建取 `commands run kb.time stamp`; 日期取 `Added:`/`Started:`(创建日), 不是修改日。
- `<slug>` 由**专题**决定, 不由序号决定: `<领域>-<专题>`; 领域枚举**单点在** `<skill>/config/project.toml` 的 `[domains]`(不足用先扩枚举再建档 —— 改配置即生效, 不触代码)。
- **立档第一步是查重, 不是取号**: 本 clone `ls memory-bank/tasks/` **且**跨工作区查重(多 clone 模式: 各工作区平级、各有独立 `.git`), 查重范围**单点在** `<skill>/config/project.toml` 的 `[siblings] tasks_dirs`(空 = 单 clone 不查跨 clone), 按 **slug 部分**比对(忽略日期前缀); 命中同名 → **追加不新建**; task key 全局唯一, 撞车 rc=1。
- **slug 禁止出现**: 轮次(`round9`/`r10`/`第十轮`)、日期(已在文件名前缀)、会话序号、编号、分支名 —— 轮次属于档案内"子任务状态表"的一行, 不属于文件名。日期时间已在文件名前缀; **同专题重复由 `kb.new task` 按 slug 查重拦住** (D9, 忽略日期时间), 手工重复 key 由 `kb.state --check` 判红。
- 必备章节: `# <文件名> — 名称`、状态行(`Status`/`Added`/`Updated`/`Summary`)、`## 原始请求`、`## 思考过程与决策`、`## 实现计划`、`## 子任务状态表`、`## 进度日志`。
- **`**Status:**` 只能取这 4 个英文词**: `In Progress`/`Open`/`Done`/`Dropped` —— 守卫用正则匹配, `kb.status` 翻转与新建件检查(`check_doc_templates`)都按词表校验; 写成中文「完成」或加前缀(`✅ 完成`)会被判**非法状态行**。旧词映射见 [doc-forms 约定](../../../memory-bank/conventions/doc-forms.md)(`Pending`→Open · `Completed`→Done · `Abandoned`→Dropped)。
- `**Summary:**` 一行摘要, 全文留在档案(消费面 = `kb.nav` 台账与 grep)。
- 引用他件 (issue/计划/报告/基线切片/坑档) 写 `**Refs:**` 行: 值 = **仓库根相对路径**, **多目标一律英文逗号、全写一行** (`·`/`、`/`;` 会被整串当成单一路径判红)。认领链**双向**: 每个被引目标都必须反向声明本档案 (HTML `doc-refs` meta / md `**Refs:** <档案路径>` 行), 单向链提交闸门判红; 双向引用须与 task.issues[] 一致, plan refs 是 task.issues[] 子集 —— 协议单点见 [doc-forms「认领链」](../../../memory-bank/conventions/doc-forms.md)。
- 迁移期档案保留 `**Legacy-ID:** TASKnnn`, 供历史文档与历史对话中的旧编号回溯。
- 一个 task key 一份 task: 同 topic issue 默认各自独立, 显式认领才共享(不逐会话建文件); 新会话追加**结论与决策**; 历史流水账原文归档在该档案的 `## 历史会话纪要 (原文归档)` 段。
- 守卫 `tests/test_memory_bank_*.py`(四分) 校验 pitfalls 索引==生成结果且索引↔文件双向一致、忽略日期前缀的 slug 唯一、命名规范、必备章节、头部词表 —— 违规让 pytest 失败。

## cap 分级(机器单点 `_common.CAP_POLICY`; 下表是它唯一的人读镜像)

> 守卫 `test_skill_cap_table_matches_cap_policy` 钉住本表与 `CAP_POLICY` 的**数值集合与行数**一致 —— **别在别处抄第三张表**。
> **触顶处置**: 目标**刚好 ≤ cap**, **禁止压文案**; 固定动作「外迁 `attachments/` → 删除死段 → 合并邻近件」; `log` 例外: append-only, 从最老一端轮转(细则见 [kb-structure.md](references/kb-structure.md))。
> **债务制**(沿革见 [plan 26-09-30-2112](../../../memory-bank/plans/26-09-30-2112-plan-memory-bank-cap-debt.html)): 除 `AGENTS.md` 外**一律不当场改** —— 尺寸是债务, 不是提交前置条件; 债务**派生**(`commands run doc.caps` 现算, 不设手写债务表), 触发点 = 提交闸门输出, 处置见收尾 DoD「cap 债务转告」。
> **`AGENTS.md` 唯一例外**: 越过 8,000 发生的是 IDE 注入 `slice(0, 8000)` **截断**(尾部对模型真不可见) —— 超限即拦、**不进债务清单**; 削薄只需回到 ≤ 8,000(细节下沉, 原位留指针)。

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

拆超标文档的**五步配方**、三行头元数据、cap 与流水轮转、脚本清单、存量切片四条约定(冻结只读)、检索纪律(kb.active → README 路由 → grep 兜底; 禁止整读)、扩类扩目录三处同步 —— 全在 **[references/kb-structure.md](references/kb-structure.md)**, 要动知识库结构时才读;
换项目怎么把整套 skill 搬走见 **[references/PORTING.md](references/PORTING.md)**。

## 反模式

- 往 active-context 存量切片里追加长纪要(已冻结只读) → 膨胀成流水账, 跨会话定位不到"任务档案在哪"。
- 规则写成"跨会话的**大**任务要立档"这类不可判定措辞 → 无阈值 = 不执行。
- 基线数字手抄到 README/AGENTS/档案 → 必然漂移; 只写切片, 正文写「见 kb.baseline」(守卫判据族 B)。
- 用"全局单调序号"当档案主键(TASKnnn) → 并行 clone 各自发号必然撞号; 档案主键是 **slug**(查重忽略日期时间, D9), 时间戳只是制品文件名前缀 —— 26-12-03 起档案也统一到分, 续作仍写回**同一 slug 档案**, 不按当前时刻另建文件。`active-context/` 切片同样带时分, 两者靠目录与主键语义区分。
- 结构类反模式(切片截断 / `_recent.md` 缓存 / clone 标记 / 长青内容 / instructions 错位 / 手改索引)见 [references/kb-structure.md](references/kb-structure.md)。
