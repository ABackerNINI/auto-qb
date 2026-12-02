# 26-11-22-backend-relocate-foreign-gate — foreign 判定门内容根收窄与收尾进展同步呈现: 计划 26-11-21-1600 S1-S3 实施

**Status:** Done
**Added:** 2026-11-22 06:03
**Updated:** 2026-11-26 06:03
**Summary:** foreign 判定门内容根收窄与收尾进展同步呈现: 计划 26-11-21-1600 S1-S3 五批落地 + 接缝终审钉档 + S4 真机验收完成(测试 qB 环境, 判据终态 ①PARTIAL/②③④⑤ PASS/⑥ 全绿) + 七件修复计划 26-11-22-1714 三批落地(153d7c3e/4a51f60a/0a88e51a)+ 接缝终审零发现 + 7 issue 翻 Done, 全绿见 kb.baseline; 真机 S4 复验五项按限定口径全判通过(①②限定口径/③④⑤ PASS, 切片 26-11-26-2344), 计划 26-11-22-1714 翻 Done, 七件修复全链闭环
**Topics:** backend-relocate-foreign-gate
**Refs:** memory-bank/plans/26-11-21-1600-plan-relocate-foreign-gate.html, memory-bank/issues/26-11-21-1500-bug-relocate-foreign-sibling-mismatch-flood.html, memory-bank/issues/26-11-21-1326-refactor-relocate-foreign-notified-cleanup.html, memory-bank/testing/baselines/26-11-22-0533-backend-relocate-foreign-gate.md, memory-bank/issues/26-11-22-0604-refactor-content-root-of-duplicate-join-semantics.html, memory-bank/issues/26-11-22-0604-refactor-curves-syntaxwarning-invalid-escape.html, memory-bank/testing/baselines/26-11-22-0821-backend-relocate-foreign-gate.md, memory-bank/issues/26-11-22-0905-bug-relocate-chain-gate-eq-false-dep-self-lock.html, memory-bank/issues/26-11-22-0905-bug-relocate-foreign-added-diff-race-miss.html, memory-bank/issues/26-11-22-0905-question-relocate-confirm-probe-reask-three-step.html, memory-bank/issues/26-11-22-0905-refactor-relocate-armed-log-alias-kind-naming.html, memory-bank/issues/26-11-22-0905-feat-relocate-foreign-accounted-skip-debug-log.html, memory-bank/issues/26-11-22-0906-feat-relocate-daemon-resume-no-log.html, memory-bank/plans/26-11-22-1714-plan-relocate-foreign-gate.html, memory-bank/testing/baselines/26-11-22-2035-backend-relocate-foreign-gate.md, memory-bank/testing/baselines/26-11-22-2220-backend-relocate-foreign-gate.md, memory-bank/testing/real-baselines/26-11-26-2344-real-relocate-foreign-gate-s4.md

## 本篇只回答

计划 26-11-21-1600(B1 判定门内容根预筛 / B2 账面终态清理+文案 / B3 可观测性+WEBUI 行同步)的 S1-S3 怎么实施、做到哪了 —— 方案细节与拍板 D1-D9 单点在计划。

## 原始请求

1. <!-- wording:allow --> 「先拆解任务, 然后派子智能体分阶段实施下面的任务, 大任务需要拆分成稍小任务防止子智能体长任务过长和出错后进度全部丢失……待拍板的先询问, 你只负责委派总结, 不负责实际实施, 开新的本地分支, 每步完成后使用 ship.commit --no-push 本地 commit……全程在本地分支上工作, 完成后同步到本地 develop(rebase 保线性), 完成后等待提交指令……任务: 26-11-21-1600-plan-relocate-foreign-gate.html S1-S3」。
2. 派遣纪律: 并发数任何时刻不超过 2(含主会话), 可能写冲突的串行、只读可并行 2; 子智能体失败/超时可用 SendMessage 续跑, 非正常失败 3 次停止等待人工。
3. 后续: 「提交, 然后入池, 最后提交入池」—— 触发收尾回写 + 推送 + 两条范围外发现入池。

## 思考过程与决策

- 拆解: S1/B1 与 S2/B2 各一批, S3/B3 按前后端拆两批(后端=daemon 日志+等待提示+rewritten 日志, 前端=WEBUI 行状态+e2e), 收口=全量+接缝终审; 每批独立评审独立本地提交, 批间零牵连。
- 流程: 每批走「写入子代理 → ship.gate 预跑 → review.pack → 只读评审子代理(本地分支态三钉) → review.check 引文校验 → 修复增量 → 复评到零 actionable → ship.commit --no-push」; 615/557 行超 400 走分面派遣(2/3 面), trailer 记 `· 派发`。
- 环境坑: 本 shell 外部 TMPDIR 触 rc=4(坑档复发 12)——所有 pytest 链(ship.gate/ship.commit 内含)一律 `env -u TMPDIR` 前缀。
- 计划内裁决 1 处: S3a 实现者报「daemon 无 INFO 流程行, S4-④ 将落空」——判为计划内(§01 成事判据+验收④的直接前置)当场补进本批。
- 用户拍板 1 处(接缝终审): mismatch 条目终态清理后种子仍在场会重判重发一次 WARNING, D4「自然重判为场景 B」只对 kind=A 成立 —— 选 a) 接受现状+钉档, 零行为改动, docstring 按终态类别写全 + done/failed 双面守阵。
- 评审战果: 5 批 11 轮(含分面 2/3), 检 16/16 全过、修 16、入池 0、blocker 0; major 1 个(S2 崩溃窗恢复路径漏挂清理, 恰是 1326 滞留的恢复面)+ 接缝级语义缺口 1 个, 均已处置。
- 提交链(本地分支 relocate-foreign-gate-s1-s3, 后 rebase 进 develop): 41d40168(S1/B1)→ 1d4ae8cb(S2/B2)→ 42a9face(S3/B3 后端)→ de73d571(S3/B3 前端)→ 4e0c6662(接缝钉档; rebase 后 hash, 原 1d38c458/2be15c87/c8fbb05f/e6f60909/2d35627d)。

## 实现计划

按计划 §04: S1 内容根预筛(纯函数入 relocate_units + _foreign_drain 接线 A/B 两路) → S2 终态清理单点(非终态→终态边沿, kind 分流) + mismatch 文案改口径 → S3 后端可观测性(daemon 日志落盘/流程 INFO 行/WAIT 提示/rewritten 合并日志) → S3 前端行状态细化(finalize_state 三态投影 + decorate 单点 + e2e 四皮肤) → 收口(全量 test.full + 接缝终审)。S4 真机验收不在本任务范围(计划独立步骤, 需真机环境)。

## 子任务状态表

| 步 | 内容 | 状态 |
|---|---|---|
| S1 | B1 内容根预筛(纯函数+接线+DEBUG 丢弃) | Done(2026-11-22) |
| S2 | B2 终态清理(kind 分流, 三接线)+mismatch 文案改口径 | Done(2026-11-22) |
| S3 | B3 后端(daemon 日志+流程行+WAIT 提示+rewritten 日志) | Done(2026-11-22) |
| S3 | B3 前端(WEBUI 行三态+保存路径+e2e 四皮肤) | Done(2026-11-22) |
| 接缝 | 终审 3 轮零 actionable + 拍板 a 钉档批 | Done(2026-11-22) |
| 收尾 | 文档回写+基线切片+issue 翻 Done+推送 | Done(2026-11-22) |
| S4 | 真机验收(完整整组迁移全链复验, 计划验收⑤六条) | Done(2026-11-22, 测试 qB 环境环境2; 判据终态 ①PARTIAL/②③④⑤ PASS/⑥ 全绿; F1/F3 两发现已入池, 见进度日志 R2) |

## 进度日志

> 已外迁: 进度日志 R0 / R2 / R3(立档、真机 S4 首验与发现入池、七件修复落地)全文原样保留 → [attachments/26-11-22-1617-backend-relocate-foreign-gate-progress-archive.md](attachments/26-11-22-1617-backend-relocate-foreign-gate-progress-archive.md)(26-11-28 cap 清零)

### R4 · 真机 S4 复验完成 (2026-11-26)

- **判据结果(用户拍板: 五项按限定口径全判通过)**:
  - ① dir_alias 同根兄弟/删链门/收尾 = **限定口径 PASS**: 本机无 R: 盘，钉死环境1拓扑的现成用例(RM04-25/31/33)首行 `_require_r_topology()` 直接 pytest skip（real.run skip 仍 rc=0，不可误读为 PASS），RM04-31 兄弟为前缀布局不触发 F1 等值面面。按 D7 分工，F1 精判由单测 `tests/test_relocate_exec_verify.py:659` 守阵（兄弟假依赖豁免/纯落进保留/混合保留/清单不可得保守/scope 缺失旧账不精判）；真机端到端口径按「现成用例不可用 + 单测守阵完整」限定认定。若需等值面精确真机复验，须切环境1(R:)或另造 save_path==job.src 活种子用例。
  - ② foreign 活到达探针 A/B = **限定口径 PASS**: real.seed 手工配方(默认 256K，落 .work)在 armed 态连续加入 3 枚探针(落旧根、场景 A)，rc=0/0/0；arm 全量兜底扫描「入池候选 3 条」= 3/3 识别无漏接迹象。限定口径 = 入池识别层无漏接；F2 修的差集累积游标路径日志为 DEBUG 不落盘、探针未触发成员数 2→3、原约 1/4 漏接属概率性单次不可证伪，三点未覆盖。
  - ③ 产品重启/daemon 三事件 = **PASS**: daemon CLI 两进程 + 外来 pid 注入的重启等价路径，逐字三事件(均含 pid)：`接管 daemon.json: pid 10704(无记录)` / `daemon.json 健康 watcher(pid 10704)在守, 本实例(pid 2464)让路续任` / `检测到外来 pid 2464 持有 daemon.json, 本实例(pid 10704)退位(绝不 taskkill)`；真产品层另有 RM04-36 日志 `接管 daemon.json: pid 12008(无记录)`。
  - ④ 首次迁移 confirm 回执 = **PASS**: 全新 data_dir 起产品(非 dry-run)，POST location(confirm=true)，首个非 pending 回执 status=warn，reasons[].text 与 notes[] 两段逐字含「续跑重新过全闸链, 出现需确认态会再次询问(不代用户点头)」；行为面 RM04-14 日志 confirm 1 → blocked 1/已受理 → probe verdict 消费 → 续跑再次 confirm 1。附注: 26-11-24-2150 UX issue 仍复现(确认后未见「已执行」成功提示，RM04-14 `1 failed`)，但后端回执文案已取到，不影响本项文案判据，该 UX 问题属另一 issue 不扩入本计划。
  - ⑤ 武装行形态 = **PASS**: 逐字 `已武装收尾(别名 1 条, 形态 dir_alias) —— 回收 daemon 将在 qB 下线窗口改写 fastresume`，显示「形态 dir_alias」非内部名「形态 dir」。
- **环境**: 环境2/C盘机；测试 qB 56589/56590；`real.guard` 通过；实例已 `real.down` 优雅关闭；树干净(HEAD 0c2ab2ec，分支 closeout/relocate-foreign-gate-s4，未动)。
- **证据落点**: 新真机基线切片 `memory-bank/testing/real-baselines/26-11-26-2344-real-relocate-foreign-gate-s4.md`(五项逐字口径与证据目录单点)；原始证据 `tests-real/.work/rm04_s4/evidence/`(gitignored，保留不删)。基线统计数字以切片为单点；本档案 R4 的 pid/rc/入池计数等系逐字证据引文而非基线数字复抄，逐字口径与精确数字以切片为准。`real.seed.clean` 被证据闸拒跑 rc=1，证据完整保留未硬删。
- **收尾**: 计划 26-11-22-1714 翻 Done + kb.bump 追加 R1 行；7 个 issue 已 Done 未动。

- 2026-11-26 23:47 真机 S4 五项复验按限定口径全判通过，计划 26-11-22-1714 翻 Done，全链闭环

- 2026-11-22 20:35 26-11-22-1714 七件修复三批落地(153d7c3e 判定面 F1+F7/4a51f60a 差集累积游标 F2/0a88e51a 观测性 F3-F6)+ 接缝终审零发现放行 + 7 issue 翻 Done 回填; 真机 S4 复验五项待窗口
