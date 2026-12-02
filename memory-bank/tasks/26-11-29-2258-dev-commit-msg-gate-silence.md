# 26-11-29-dev-commit-msg-gate-silence — 提交信息 c2 裸段落警告移除+闸门展开期跳过静默化

**Status:** Done
**Added:** 2026-11-29 22:58
**Updated:** 2026-11-29 22:58
**Summary:** c2 裸段落警告移除(a5/c5 保留)+闸门展开期跳过全静默; pkg_scoped 零包提示保留; 旧 issue 26-11-17-2339 反转注记
**Topics:** dev-commit-msg-gate-silence
**Refs:** memory-bank/issues/26-11-17-2339-bug-pkg-scoped-silent-ok.html,memory-bank/active-context/26-11-29-2249-dev-commit-msg-gate-silence.md,memory-bank/testing/baselines/26-11-29-2255-dev-commit-msg-gate-silence.md

## 本篇只回答

本次提交消息机检与 ship.commit 闸门输出降噪的实施与留痕; 提交信息标签口径本身不变(单点在根 AGENTS.md「提交/PR」), 移除的只是机检对裸段落的催促警告。

## 原始请求

1. 「其中WARN "不以已知标签词开头" 经过这段时间的使用, 无法起到应有作用, 移除」
2. 「另外4条"无匹配文件"不知道为什么会有输出信息, 按command的设计哲学(成功静默)理应不输出信息」
3. 「grilling, 然后直接修改」

## 思考过程与决策

取证先行, grilling 四问用户全按推荐采纳(D1-D4):

- D1 c2 移除面 = 只删裸段落催促; 同循环 a5 全角冒号警告(段落真带标签才触发)与 c5 实测/Review 段数字检查(承载 AGENTS.md 实测口径)不在噪音面, 保留;
- D2 静默面 = run_gates 对**全部**展开期 skip 静默, 不做「无匹配文件」字符串判别 —— expand_run 的 skip 仅三处来源(两处零匹配+一处 `--with-safety` 全摘), 全摘场景可见性由 `[冒烟] 摘掉 N 个` 行保住, 全静默不产生新不可见态; skip 返回值保留供测试与程序化判别;
- D3 pkg_scoped 零包兜底提示保留 —— 它是显式调用 rc0 假绿场景, 与环境性空匹配不同;
- D4 旧 issue 26-11-17-2339 §07 补反转注记留痕(不翻原文)。

关键取证: `config.minimal.toml:15` 本就承诺「无匹配文件 → 不打提示」, 26-11-17-2339 批次给 run_gates 加可见打印时未回写该注释 —— 文档/代码矛盾坐实静默方向; `review.pack` 的「跳过: 无匹配文件」四行噪音全部来自闸门跳过分支, 不来自 pkg_scoped。

## 实现计划

单批: 取证定位 → grilling 拍板 → msg_check 删 c2 分支(`_LABEL_HEAD_RE` 随之退役, `_LABEL_FULLWIDTH_RE` 是其子集行为等价)+test_commit 契约改写(裸段落零警告) → run_gates skip 静默+test_pipeline 契约改写(跳过零输出) → 包测试 → 分批评审 → 收尾回写(issue 注记/立档/test.full/基线/kb.wrap) → 提交。

## 子任务状态表

| 步 | 内容 | 状态 |
|---|---|---|
| B1 | 取证+grilling 四问拍板(D1-D4) | Done(2026-11-29) |
| B2 | msg_check c2 移除+test_commit 契约改写 | Done(2026-11-29) |
| B3 | run_gates 跳过静默+test_pipeline 契约改写 | Done(2026-11-29) |
| B4 | 分批评审(检 1/1 修 1)+自查闭合(增量 4 行) | Done(2026-11-29) |
| B5 | 收尾: issue 反转注记+立档+test.full+基线切片+kb.wrap | Done(2026-11-29) |

## 进度日志

### R0 · 立档 (2026-11-29)

grilling 四问拍板(D1-D4 全按推荐)+单批实施+分批评审收口: msg_check 删裸段落 c2 催促(词表只剩 a5/c5 两用途), run_gates 展开期 skip 全静默(反转 26-11-17-2339 批次的可见提示), 两测试文件契约改写+docstring 口径同步; 包测试两跑全绿(数字见 kb.baseline), ship.gate 预跑绿, 评审检 1/1 修 1(minor: test_pipeline 模块头测试计划残留旧行为表述)自查闭合; pkg_scoped 零包提示按 D3 保留, 旧 issue §07 反转注记落盘。

- 2026-11-29 22:49 收尾: 立档+issue 26-11-17-2339 反转注记+test.full 全绿背书(数字见 kb.baseline)+基线切片; 评审检 1/1 修 1 自查闭合; 随本专题入库
