# 重派评审轮前必须先 post 落 void 再 dispatch: verify 只锚台账最新轮, 顺序反了想保的轮被误 void、真僵尸卡死 counts

> 摘要: 要作废一轮评审重派(空轮/派遣即死/交回不可用)时, 必须趁它还是台账最新轮时先跑 `review.dispatch.verify post` 把它落 void, 再 `review.dispatch` 开新轮 —— verify(pre/post)一律锚台账最新轮, 没有指旧轮的形参; 先重派后清僵尸会让 post 锚到新轮、控制面比对判红, 想保的新轮被误 void, 该废的旧轮留成「非 void 且无 post」僵尸, `review.findings.counts` 恒拒出。
> 触发: 评审重派, 空轮, 僵尸轮, void, review.dispatch, review.dispatch.verify, counts 拒出, 台账最新轮, 重派顺序, 误 void
**Refs:** memory-bank/tasks/26-11-29-2112-docs-doc-drift-slimming-fix.md

### 动作口径: void 先于 dispatch, 顺序不可换

- **触发**: 一轮评审需要作废重开 —— reviewer 空轮(交回零发现零台账行)、派遣即死(配额限流形, 见 `subagent-quota-kill-redispatch.md`)、或交回内容整轮不可用; 想清掉这轮再开新一轮时。
- **判别**: 症状 = `review.findings.counts` 拒出(台账存在「非 void 且无 post」的轮), 且台账里相邻两轮呈「旧轮非 void 无 post + 新轮 void=true」。机制根因: `review_dispatch.py` 的 `cmd_verify` 用 `_latest_run(runs)` 选轮 —— verify 的 void 写入(判红四条件/缺开工自检证据/分支态翻转)全部落在**台账最新轮**上; dispatch 开了新轮之后, 任何 post(哪怕传的是旧轮的控制面锚)都会因控制面与当前轮不符判红, 把新轮 void 掉, 而旧轮从此**没有任何脚本路径可落 void**。
- **处置**: 顺序纪律 —— **先落 void, 再 dispatch**: ①要作废的轮还是台账最新轮时, 跑 `commands run review.dispatch.verify ... --phase post --control-manifest <该轮 dispatch 打印的 sha256>`: 空轮/派遣即死轮会因「缺开工自检证据」被判红, 由脚本原子写 `runs.<N>.void=true` 后 STOP(判红后唯一允许的写入就是 void, 不自动回退); ②确认台账旧轮 void=true 后, 才 `commands run review.dispatch` 开新轮(轮号 = 台账最大轮 + 1, 绝不复用旧轮); ③一旦已踩反(新轮被误 void、旧轮成僵尸): 停手交人工判读台账 —— 脚本面对僵尸旧轮无自救路(verify 只认最新轮), 人工处置后按失败行指引重开轮收口, 别赌「再重派一次把状态冲对」。
- **守阵**: 无专门机检 —— `review.findings.counts` 的拒出只是**事后**暴露(僵尸已造成), 顺序纪律靠本档; 与 `review-check-after-fix.md` 的「post 先于 ingest」是同族两条时序纪律(那条管校验时机, 这条管重派时机), 共同坑面是「评审台账状态机对操作顺序敏感, 事后补救路窄」。
- **复发**: 1 (2026-11-29, doc-drift-slimming-found 批2): r1 空轮未先落 void 就重派开 r2, 随后的 post 锚到 r2 把想保的轮误 void, r1 留成僵尸卡死 counts; 重开轮后批2 评审才收口。**为何没命中**: verify 锚台账最新轮的语义只写在 `commands show review.dispatch.verify` 的注意栏里, 检索路由(README 细路由/pitfalls 索引)没有这个面 —— 本档立档补上。
