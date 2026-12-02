# 26-12-02-webui-relocate-probe-autocomplete — 整组移动探测结论自动完成与失败分流实施

**Status:** Done
**Added:** 2026-12-02 01:14
**Updated:** 2026-12-02 01:14
**Summary:** 按 26-12-02-0054 计划实施整组移动探测结论自动完成、探测中反馈与两层失败分流
**Topics:** webui-relocate-probe-autocomplete
**Refs:** memory-bank/plans/26-12-02-0054-plan-relocate-confirm-probe-reask-three-step.html, memory-bank/issues/26-11-24-2150-bug-relocate-probe-reask-ui-loop.html, memory-bank/testing/baselines/26-12-02-0554-relocate-probe-autocomplete.md, memory-bank/testing/baselines/26-12-02-0628-relocate-probe-autocomplete-final.md, memory-bank/issues/26-12-02-0658-refactor-relocate-probe-env-reason-coupling.html, memory-bank/issues/26-12-02-0658-bug-relocate-probe-sse-terminal-loss.html

## 本篇只回答

本档案只回答「26-11-24-2150 的修改计划如何落地、做到哪一步」；方案与拍板在计划件，问题事实在 issue，两者此处只引用不重写。

## 原始请求

1. 用户：「memory-bank/issues/26-11-24-2150-bug-relocate-probe-reask-ui-loop.html，grilling 然后出一个修改计划」。
2. 审问中用户连续纠正路线：Q1「不一定，看具体影响与方案」；「道路是不是走偏了，探测一同发就是了，为什么非要点第二次，非要续跑？」；确认「保留异步」后提出「从前端设计上将探测步骤区分出来……点击设定位置后显示特殊动画……探测成功后自动触发，失败给处理方案」；选第二个形态（探测结论到达后自动完成、不再问第二次）并要求旋转进度 / 按钮禁用 / 失败方案。
3. 用户纠正失败指引：「Q7 失败指引似乎有误，探测的作用是什么？是否是部署形态问题？关闭整组移动再试？等等」「其余按推荐」「关闭整组移动再试 是另一种路径，用户关心的是当前我能否把种子移到某个地方」「之前的根据错误类型给指引也是正确的，所以需要结合两者的优点」。
4. 收口：最后一轮 Q9–Q12 用户答「按推荐」；Q2 已定本轮只出计划 + 任务档案、issue 保持 Open。

## 思考过程与决策

- 走偏纠正：先替「异步 + 续跑 + 二次确认」辩护是错的。探测本身是硬约束（qB 读不到本机 src / 写不进 dst 会造成回退二次全量写盘），但「两次确认」只是闸序结果：confirm 闸在前、探测闸在后，pending 只存六键不存确认证据，重放不传 confirm 才必然再问。
- 同步探测 Same-POST 能一次确认，但会恢复 26-11-10-0638 判定的 25–35s 主循环阻塞，用户已定「保留异步」。
- 「先弹需要探测窗、回执回来再弹设定位置窗」物理上不可行：探测必须拿到 <code>dst</code>，而目标路径只在设定位置窗产生；生产侧没有只探测入口。
- 最终取 P2：选路径并确认后探测、结论到达后自动完成。以「轻量摘要 + 一致性校验」取代 D6 只存意图、D8 绝不代用户点头；缺摘要一律退 confirm 闸，守住无证据不代点头的底线。
- 失败指引两轮纠错后才定：先按 env 分类解释原因，再按用户「现在能否搬」给三条路径；关闭整组移动是有效但代价不同的路径，不能判成无效；不做一键改配置 / 清缓存。
- 拍板 D1–D11 与改判声明见计划 §06（<a href="../plans/26-12-02-0054-plan-relocate-confirm-probe-reask-three-step.html">26-12-02-0054</a>）。

## 实现计划

按计划 §04 的 S1–S7 执行，每步独立可验：

1. S1：pending 写入 <code>confirm_evidence</code> 轻量摘要与 docstring 同步。
2. S2：重放前一致性校验，一致继承确认，不一致 / 缺摘要退 confirm 闸；指纹与防自环防御不动。
3. S3：前端 warn 受理收框、探测中模态（环形 spinner + 禁用确认钮 + 取消）、跨 waitCmd 的 cmd_id 终态分派。
4. S4：失败窗两层呈现（env 分类 + 三路径），重试 = 新命令 + 重新确认。
5. S5：守阵改造与新增负例，按计划列明的必改 / 必补 / 不动三栏执行。
6. S6：真机新切片与 RM04 复验，旧 S4④ 判据冻结。
7. S7：实施完成回写 issue §07 反转注记与状态、任务档案与切片收尾。

## 子任务状态表

| 步 | 内容 | 状态 |
|---|---|---|
| S1 | pending 摘要字段与写入点 | Done |
| S2 | 重放一致性校验与退闸分支 | Done |
| S3 | 探测中模态与 cmd_id 终态分派 | Done |
| S4 | 失败窗两层分流 | Done |
| S5 | 守阵改判与负例补齐 | Done |
| S6 | 真机新切片与 RM04 复验 | BLOCKED（本轮未执行，旧 S4④ 切片冻结；需上机专场） |
| S7 | issue / 档案 / 切片回写 | Done |

## 进度日志

### R0 · 立档 (2026-12-02)

- 本轮完成 grilling 收口与计划成稿，未改产品代码；issue 26-11-24-2150 保持 Open。
- 计划与档案由命令创建，双向认领链已补齐（issue 的 doc-refs 现含计划与本档案）。
- 设计树已收口：Q1–Q12 全部落定，无遗留待拍板分叉；实施按计划 §04 S1–S7 推进。
- review: F1(minor, 引文 PASS) 计划 §07 把「指纹漂移」误列进摘要一致性退闸面 —— 已拆为独立行，按 S2 沿用「队首保留 + 重 kick」；F2(major, 引文 PASS) 进程重启清 receipt_ids 不影响摘要校验 —— 已拆为回执补发面并写明自动完成仍发生、无 cmd_id 不补发终态（T4/D8 语义）。两条均当场修复；无 blocker；自查增量 9 行(阈值 30) → 自查闭合，不重派复评；文档面无可执行测试，kb.check 与 kb.docmap 复核通过。

### R1 · 实施与验收 (2026-12-02)

- 后端 S1/S2 完成：pending 增轻量确认摘要（7 项字段），重放前重算比对，一致继承 confirm 自动完成，缺摘要/不一致/多组拆组退 confirm 闸；探测中回执文案同步校正。
- 前端 S3/S4 完成：probing 哨兵 + 探测中模态（环形 spinner、确认钮禁用、取消保留）+ 晚到同 cmd_id 一次性分派 + 两层失败窗（env 分类解释 + 三路径）。
- 验收：后端定向 33 条、前端定向 73 条由主会话独立复跑全绿；实施后全量闸门全绿（数字见本轮基线）。E2E 几何用例未改，真机未在本轮执行。
- 残余风险：env 分类靠后端 reason 文案标记（无显式字段）；SSE 断线期间终态会丢、探测中模态无超时兜底（刷新后丢弃仍属 D8 明示限制）。两项均未扩入本计划，已分别入池为 `26-12-02-0658-refactor-relocate-probe-env-reason-coupling`、`26-12-02-0658-bug-relocate-probe-sse-terminal-loss`（均 Open，待排期；认领链已双向补链）。

### R2 · 收尾回写 (2026-12-02)

- S6 真机 BLOCKED：计划 §04 S6 要求的「新真机切片替代 26-11-26-2344 S4④ 旧判据 + RM04-35/36/37 复验」本轮未执行；旧判据切片原文冻结不改，真机复验留待上机专场（功能需 qB 真执行才完全成立，不以自动化全绿冒充真机判据）。
- S7 回写：issue 26-11-24-2150 §07 补实际修法 / 验证 / 改道说明 / 真机 BLOCKED 留痕并翻 Done；本档案 S1–S5/S7 收口、S6 标 BLOCKED；基线切片记本轮全量实测（见 kb.baseline 最新）；计划件变更记录 R2 说明实现与真机缺口。
- 会话切片走 kb.wrap 落 webui-relocate-probe-autocomplete 专题；D6 / D8 原计划件与 26-11-22-0905 冻结不动，改判留痕只在计划 §06。

- 2026-12-02 05:56 整组移动探测自动完成改造 S1-S5/S7 落地：确认摘要+一致性校验、探测中模态与晚到分派、两层失败窗；定向与全量全绿见 kb.baseline；S6 真机 BLOCKED 留上机专场

### R3 · 提交前评审 (2026-12-02)

- r2 三面评审：正确性面 F1(major) —— 晚到 ok+confirm 桶被前端当成功 toast，退闸重问在 UI 层失效；测试缺口面 F2/F3/F4(minor) —— `confirm_evidence` 合并/深拷/单一构造函数三处无直接断言；安全面零发现。四条引文逐字过检、均相关，全部当场修复。
- 修复：F1 在 `_relocateProbeTerminal` 成功分支先读 confirm 桶，>0 走 `_relocateProbeConfirm` 复用确认框 + `repost(true)` 带 confirm 重发（闭包丢失时以回执 hashes/target 兜底），不谎报成功；F2-F4 补三条纯函数/深拷/合并边界用例。
- 修复后定向（后端 48 / 前端 51）与最终全量由主会话独立复跑全绿，终版数字见 kb.baseline 最新切片；r3 复评轮检验增量闭合。
- 一轮曾因派单后翻转计划状态导致 r1 快照失配，按规程作废重开 r2；此后评审期间未再改可评文件。
