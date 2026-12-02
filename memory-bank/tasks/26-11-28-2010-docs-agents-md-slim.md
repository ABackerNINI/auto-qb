# 26-11-28-docs-agents-md-slim — AGENTS.md 瘦身施工(7984→4568)与 agent-docs skill 沉淀

**Status:** Done
**Added:** 2026-11-28 20:10
**Updated:** 2026-11-29 20:10
**Summary:** AGENTS.md 7984→4568 字符(-43%)落地; 瘦身口径沉淀为通用 skill agent-docs; 4 处锚点回写+双向回验; 评审两轮 9 发现 8 修 1 入池
**Topics:** docs-agents-md-slim
**Refs:** memory-bank/plans/26-11-28-1705-plan-agents-md-slim.html

## 本篇只回答

AGENTS.md 瘦身这一轮怎么做的(计划/施工/评审/收尾全链路), 以及瘦身的可复用口径沉淀在哪。

## 原始请求

1. AGENTS.md 瘦身: 文案简洁高效利于 agent 读取, 修剪利于人类阅读的符号; 重新梳理组织结构; 移除过时文案; 低频信息移出。
2. grilling 出修改方案(三轮收敛, D1-D7 拍板)。
3. 评审意见: commands skill 必读需提前; 命令节复述 test 命令需斟酌; AGENTS.md 是 harness 注入的冷启动上下文。
4. 评审意见: 装饰三分类(加粗/箭头/行文引号清, 锚点引文与结果行留)。
5. 结合本轮与前几轮经验写通用文档产出 skill(agent-docs), 注意通用性; DO NOT USE FOR 不引用其他 skill; skill 自身不得违反自身规范(装饰字符/空格/「」)。
6. 批准施工。

## 思考过程与决策

计划单点: `memory-bank/plans/26-11-28-1705-plan-agents-md-slim.html`(D1-D9 拍板表)。关键取舍:
- D3 用户原则: 高频高价值信息可重复(防 agent 没读到对应文档出错), 低频低价值逐件归位。
- D8 冷启动自含: 注入时刻 agent 无其他上下文, 行为硬规则必须自含; commands 引擎前置。
- D9 装饰三分类; 口径沉淀入 agent-docs skill 铁律 4/5。
- D1: HARD_CAPS 8000 与测试不动; 头部自限预算 5000。

## 实现计划

按计划件 §04 六步: 整文件替换 → 4 处锚点回写(collaboration.md:14,47,49 / memory-bank SKILL.md:14 / anchor-quote.md:24-25 / README.md:19) → rg 双向回验 → doc.caps → test.full → code-review 收尾。

## 子任务状态表

| 步 | 内容 | 状态 |
|---|---|---|
| 1 | 计划件 kb.new plan + 新稿附件(D1-D9) | Done(2026-11-28) |
| 2 | 通用 skill agent-docs 建立+自洽清理 | Done(2026-11-28) |
| 3 | 施工: AGENTS.md 整文件替换(4568, LF 归一) | Done(2026-11-28) |
| 4 | 锚点回写 4 处 + rg 双向回验(全绿) | Done(2026-11-28) |
| 5 | doc.caps 全项 PASS + test.full 全绿(见 kb.baseline) | Done(2026-11-28) |
| 6 | 评审两轮(9 发现: 8 修 1 入池 26-11-28-1931), 零 actionable | Done(2026-11-28) |
| 7 | 收尾: 切片+立档+基线 | Done(2026-11-28) |
| 8 | commit/push | Open(等用户显式「提交」) |

## 进度日志

### R0 · 立档 (2026-11-28)

grilling 三轮出计划件与新稿附件; 用户四轮审核意见(commands 前移/删复述清单/冷启动自含/装饰三分类)全部吸收; 批准后施工: AGENTS.md 7984→4568(LF 归一), 4 处锚点回写全验绿, doc.caps 全项 PASS, test.full 全绿(见 kb.baseline); 评审两轮 T9/P9/修8/入池1 零 actionable; 新坑档 write-tool-crlf-char-cap(Write 工具 CRLF+read_text 口径漂移); 新 skill agent-docs(2915 字符, 已注册); issue 26-11-28-1931(SKILL_CAPS 缺 agent-docs 条目)入池待裁决。踩已记坑一处(wrap-did-test-numbers 复发+1: 档案/切片手抄测试数字, WARN 在眼前未当约束执行), 已改「全绿(见 kb.baseline)」。交付动作走 AGENTS.md「提交/PR」触发词口径。

- 2026-11-29 19:02 复核瘦身计划验收证据后将 26-11-28-1705 翻 Done: AGENTS.md 与附件逐字一致(4568/8000), 施工提交 800fbb21 与全量测试基线 26-11-28-2000 在盘
- review: 计划状态批首轮 F1(minor, §05 下一步文案与 Done 矛盾)已修; 引文校验通过; kb.check/doc.links/ship.gate 全绿; 增量自查闭合
