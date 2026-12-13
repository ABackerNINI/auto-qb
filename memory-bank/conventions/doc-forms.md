# 文档形态与制品协议 (四工位 + 一套协议)

> 摘要: 计划 / 报告 / issue / 任务档案四类制品的「放哪、叫什么、状态怎么流转」—— 记一件事之前先读这张决策树。
> 触发: 写计划/报告, 入池, 立档, 制品放哪, doc-topic, 状态词, 认领链, 计划改版, kb.new

## 四工位 (类型 token = 新件文件名的第二段)

| 工位 | 回答什么 | 目录 | 载体 | 寿命 | 唯一权威 |
|---|---|---|---|---|---|
| issue | 要不要修、什么时候修 | `memory-bank/issues/` | HTML | 终态即冻结 | 优先级与排期 |
| plan | 怎么修、为什么这么修 | `memory-bank/plans/` | HTML | **拍板后冻结** | 方案与取舍 |
| report | 当时现场是什么样 | `memory-bank/reports/` | HTML | 出厂即冻结 | 证据快照 |
| task | 实际怎么修、做到哪了 | `memory-bank/tasks/` | Markdown(存量 .md 冻结) / YAML(新件) | **唯一滚动更新** | 机器区步骤/事件 |

> 每条事实**只在一个工位有权威** —— 同一件事的其余件只引用、不重写 (重写必然漂移)。
> 旧路径已废: `docs/plans/` → `memory-bank/plans/` · `docs/*.html`(报告) → `memory-bank/reports/` (2026-09-23 迁入)。
> 渲染边界(2026-11-14): 四工位视觉规格单点在 memory-bank skill `templates/`; 制品不走 `delivery-artifact` skill, 它只管四工位外的可视化交付物(原型/Stage/PPT/演示页)。

## 决策树: 要记一件事 → 放哪儿

写前自检两问: 读者在**做事**还是**理解**? 在**获取技能**还是**应用技能**? (不建四象限目录)
答案落成 **Form**: `reference`(事实/参数) · `how-to`(步骤) · `explanation`(设计取舍); 它切内容形态, 与四工位正交, 四工位不改名。

| 这一轮做的事 | 放 | 形态判定 (Form) |
|---|---|---|
| 撞见计划外的问题, 暂不修 | `issues/<stamp>-<type>-<slug>.html` (create-issue skill; 入池/翻状态走 `kb.new issue`/`kb.status`) | `how-to`(复现) + `reference`(事实) |
| 要改动, 需方案与拍板 | `plans/<stamp>-plan-<topic>.html` | `explanation` |
| 审计 / 故障取证 / 可行性分析 | `reports/<stamp>-report-<topic>.html` | `explanation` |
| 跨会话推进的专题 (≥2 会话 / ≥5 轮指令 / 出现波次表述) | `tasks/YY-MM-DD-HHMM-<领域>-<专题>.md` (memory-bank skill; 存量时分取 git 首次提交) | `explanation` |
| 本次会话做到哪 | `kb.active` 现算时间流(task 事件/状态 + plan/issue 戳 + 冻结切片, 零写入) | `reference` |
| 长期结论 / 已实现事实 | 主题文档(`architecture/` · `conventions/` · `projectbrief.md`; 演进叙事在 tasks/plans 原始件) | `explanation`(结论) / `reference`(事实表) |

## 命名 (新件强制; 存量豁免)

- 新件: `YY-MM-DD-HHMM-<type>-<topic>.html`(时间戳用 `commands run kb.time stamp` 取当前值), `<type>` ∈ `plan` / `report`。
- 存量计划与报告(2026-09-23 前)**不改名** —— 类型由所在目录 + `doc-type` meta 判定。
- 一篇一件事; **计划改版 = 同文件内 `## 变更记录` + 抬 `doc-updated`**, 禁堆 `-v2`/`-v3`/`-roundN` 新文件。

## meta 协议 (`doc-*`)

```html
<meta name="doc-type" content="plan">            <!-- plan | report -->
<meta name="doc-topic" content="<专题 kebab>">    <!-- 跨形态视图串联键; 不参与 task 身份/合并 -->
<meta name="doc-status" content="Open">           <!-- 5 词表, 见下 -->
<meta name="doc-added" content="26-09-23-1959">
<meta name="doc-updated" content="26-09-23-1959">
<meta name="doc-refs" content="认领链目标的仓库根相对路径 (逗号分隔, 见「认领链」)">
<meta name="doc-see" content="相关引用目标的仓库根相对路径 (逗号分隔, 见「相关引用」)">
```

- 档案 (md): `**Status:**` / `**Added:**` / `**Updated:**` / `**Summary:**` 承载同义字段 + `**Topics:** <专题>` 视图主键, 引用他件写 `**Refs:**` (多对多仍走 Refs)。
- **主键形态 (单值, 2026-10-18 收紧)**: 档案 `**Topics:**` 与四形态 `doc-topic` 只能一个 kebab 主键 (`^[a-z0-9]+(-[a-z0-9]+)*$`); 逗号复合键会被当单键 → 检索落空 / 视图错分组 / 名录异形 (issue 26-10-18-0858; `kb.pit show doc-topics-comma-composite`)。多对多走 `**Refs:**` 双向链 (见「认领链」), 不占主键; `gen_doc_map --check` 对逗号/非 kebab 判红。**反例**: `**Topics:** webui-detail-panel-redesign, webui-drawer-templates`。
- issue: 保留 `issue-*` meta (生成器数据源), 新增 `doc-topic` / `doc-refs`。
- **不做字段改名** —— 漂移源是状态词, 不是字段名; 生成器里一张映射表 (单点)。

## 状态词 (5 词, 四形态共用)

`Open` → `In Progress` → `Done` | `Dropped` | `Superseded`

映射: issue `Fixed`→Done / `WontFix`→Dropped / `Duplicate`→Superseded; 档案 `Pending`→Open / `Completed`→Done / `Abandoned`→Dropped; plan Open/In Progress/Superseded; report 出厂即 `Done`(不得停在 Open/In Progress, 退役只走 Dropped/Superseded; 机检 `test_docs_forms.py::test_reports_are_done`)。

> **单点**: 5 词表定义在 `_common.DOC_STATUSES` (gen_doc_map 与 test_docs_forms import 同源, 不手抄); 表外值被 `kb.status` 与 `gen_doc_map --check` 拒 (2026-10-16, `kb.pit show doc-status-meta`)。与档案 4 词表 (`In Progress/Open/Done/Dropped`) 不同, 别套用。

> 已外迁: 索引与检索(kb.nav / 索引退役 / pitfalls 生成索引 / 机检) → [attachments/doc-forms-index-retrieval.md](attachments/doc-forms-index-retrieval.md)(2026-11-22 cap 清零)

## 认领链

issue 被认领 → 两侧都记引用 (issue 的 `doc-refs` ↔ 档案的 `**Refs:**`), 生成器校验双向一致, 缺链即闸门红。
「要修吗 / 什么时候修」的答案永远在 issue 侧; 「修到哪了」在档案侧。默认每 issue 自带独立 task(key=slug, issues=[自己]); 共享只由 `kb.new plan --issues` / `--task-key` 显式认领; 双向引用须与 task.issues[] 一致。
**认领口径**: issue 保持 `Open`, task 首步启动机器派生 `In Progress`, 无需 agent 认领; 本节只管双向引用。

- **声明方式**: HTML 用 `<meta name="doc-refs">`, md (任务档案/切片/坑档) 用首个 `**Refs:**` 行; 值=仓库根相对路径, 多目标英文逗号全写一行; `·`/`、`/`;`/`|` 会整串当单一路径判「目标不存在」。只校验声明过的件, 未声明豁免。
- **合法目标**: 能反向声明的文件 (四形态件/基线切片/坑档/active-context 切片) 都合法; 反向声明=目标件写一行 `**Refs:** <引用方路径>` (md 建议三行头后); 引向无法反向声明的文件判红。
> 已外迁: 导航页口径(kb.nav 五态渲染 / basename 归档回退退役) → [attachments/doc-forms-index-retrieval.md](attachments/doc-forms-index-retrieval.md)「导航页口径」(2026-12-11 cap 清零)
- **机检单点**: `gen_doc_map.py --check` (提交闸门 memory-bank/ 与 kb 包 kb.docmap; 2026-11-17 S2 摘出 kb.check 默认链 —— fail-closed 空库判红; 2026-10-03 自 test_docs_forms 下沉同函数复验), 声明方=四形态全量; P4 另挂 `kb.state --check` 绑定闸: key 唯一 / 多 issue task 有 plan 或 adoption / issue ref ↔ task.issues[] 双向 / plan refs 是 task.issues[] 子集。

## 相关引用

「相关但不认领」的件间引用, 与认领 (归属) 严格区分: 认领是义务 (双向), 相关是事实 (单向)。写盘面只有声明方一处, 反向边由生成器读时补齐 —— 绝不写回目标件 (目标常是冻结件, 强制双向等于要求改冻结件)。

- **声明方式**: HTML 三形态 (plan/report/issue) 用 `<meta name="doc-see">`; 值=仓库根相对路径, 多目标英文逗号全写一行。md / task yaml 本期不作声明方。
- **目标范围**: memory-bank 内任意件 (含 task yaml / 坑档 / 切片), 不限四形态。
- **单向声明 + 读时对称闭包**: 写盘面只有声明方一处; 反向边由 `gen_doc_map` 在输出时补齐 (`--all` / `--topic` / 默认视图每行末追加 `see` 段), 不写盘、不改 items 本体。
- **与认领互斥**: 同一对件既写 `doc-see` 又出现在本件 `doc-refs` 里 → 判红; 相关与认领二选一。
- **校验三条** (只对声明过 `doc-see` 的件生效): ①目标在 memory-bank 内且存在 ②非自我引用 ③不与本件 `doc-refs` 重叠。
- **命令面**: `kb.ref --see` / `kb.new --see` 待 S3 落地 (本批未实装, 见 [26-12-13-1836 计划](../plans/26-12-13-1836-plan-kb-see-form.html) §04 cmd 步)。

## 创建/更新方式 (命令化, 2026-10-17)

一次逻辑动作 = **一条命令 + 一次填空**: 时间戳 / 命名 / 头部字段派生面零手写; 命令是上面规范的执行器, 不是第二套规范 ([26-10-17-0527](../plans/26-10-17-0527-plan-memory-bank-doc-pipeline.html) 随 P1/P2/P3 落地)。文档只写 task id, 不抄命令本体 (`commands run doc.drift` 判红)。

| 动作 | 命令 (task id) | 派生 (零手写) |
|---|---|---|
| 新建计划 | `commands run kb.new plan --title ".." --topic <kebab>` | 戳 / 命名 / 头部 / SLOT + 默认独立 plan task(key=plan topic); 建 task 时 `--steps` 必填(缺则 rc=1 零落盘), `--no-task "理由"` 豁免 steps 必填; `--issues a,b,c` 只收编全 open 的 steps_provisional 占位、原占位 Dropped; 无 `--issues` 不吞 issue |
| 新建任务档案 | `commands run kb.new task --title ".." --topic <领域>-<专题>` | 同上 + Summary 预填 (裁定 A1) + key 全局唯一(撞车 rc=1) + 查重(含跨 clone); `--from-issue` 按需认领历史 issue; 不按 topic 合并; 新档 `.yaml`, 存量 `.md` 冻结 |
| 新建报告 | `commands run kb.new report --title ".." --topic <kebab>` | 同上; **出厂即 Done** (快照终态) |
| 新建 issue | `commands run kb.new issue <slug> --type <8 类之一> --title ".." --summary ".." [--tier|--module|--reporter|--topic]` | 戳 / 命名 / 头部 / badge + 独立 task(key=slug, issues=[自己], verify 占位, steps_provisional true); 不查同 topic; `--task-key` 才显式共享; 流程语义见 create-issue skill |
| 新建坑档 | `commands run kb.new pitfall --class <7 类之一> --title ".." --topic <slug> --triggers "词, 词"` | 三行头 (摘要预填; **触发词走参数** —— 路由判断不可派生, 裁定 A7 参数分支) |
| 基线切片(自动) | 提交链 `ship.commit` 真跑 `test.full` 后自动生成, 无命令、无 `--total` | 从 `.test-reports/last.json` 渲染数字 / 耗时 / 覆盖率并随该笔提交暂存; `kb.baseline` 只读查询 (见 testing/baseline.md) |
| 翻转状态 | `commands run kb.status <path> <to>` | 词表校验 (单点 import) / 抬 doc-updated 或 Updated; 只走终态 `Dropped`/`Superseded` |
| 步骤/hold | `kb.step -- <address> <id> <state>` / `kb.state -- <address> --hold "理由"` (寻址见下) | step+events+checksum; 歧义 rc=1 零写入; 级联只认显式绑定; 首步自动 In Progress, 全 done+证据无 hold 自动 Done; `--check` 只读 |
| 改版落盘 | `commands run kb.bump <path> --note ".."` | 抬 doc-updated + 变更记录追加 R 行 / 档案抬 Updated; 切片冻结不改 |
| 收尾机械面 | `commands run kb.wrap -- --topic <slug> --did ".."` | task 事件+checksum (切片冻结, 不建/不抬); 地址也可由 --key/--issue/--plan 显式指定, 歧义 rc=1 列候选零写入; 最近改动看 `kb.active` |

- **专题主键两形态全族等价** (issue 26-11-08-1131): 表内 `--topic` 与位置参数等价 (issue 族位置=slug, 其余=专题主键); 非 issue 族同给异值即拒, issue 缺位置时 `--topic` 兼作 slug, 给足时仍覆盖 doc-topic (默认=slug)。
- 命令建后留 `<!-- SLOT: -->` 填空标记 (判断面), **头部区零 SLOT**; 新增面守卫判红残留 (坑档/进展件无时间戳, 不在扫描面, 由既有守卫兜底)。
- `--refs` 走 D4 双向补链: 目标件自动反向声明, 只动元数据行, 幂等 (见上「认领链」)。
- **存量切片冻结只读** (kb.new 不建); issues 已入列 (2026-11-07 D2): 入池 `kb.new issue` / 终态 `kb.status`, 流程语义见 create-issue skill。
- **伞形档案与派生计划各持不同 key 时用档案锚点**: `kb.wrap -- --topic <slug> --archive <档案 Topics 键>` 中 `--archive` 仅兜底地址 (地址亦可用 --key/--issue/--plan 显式给出; topic 仅唯一命中兼容; 多份 rc=1 列候选; 不猜 key); **不要改档案 Topics** —— 档案键是件自身身份, 不随计划变。

## task 寻址

`<address>` 按制品定位 task，不按 topic 合并身份；顺序固定：
1. task key 或 YAML 路径；
2. issue slug 或 .html 路径；
3. plan topic 或 .html 路径；
4. 旧 topic 仅唯一别名。
多份命中=歧义: rc=1 列候选(key/绑定 issue/status/下一步)，零写入。
显式绑定只认 task 的 plan 与 `issues[]`；级联/认链/wrap 沿此边。
doc-topic、位置参数、`--topic` 只做视图，不产生共享或认领。
共享只由显式动作建立: plan `--issues` 收编 issue, issue/plan `--task-key` 指定伴随 task, task `--from-issue` 认领历史 issue。

- 剩余人工步骤的量化口径 (判断 / 条件 / **机械 0**) 与输出契约: 计划 §05。