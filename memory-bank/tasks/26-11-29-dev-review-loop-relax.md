# 26-11-29-dev-review-loop-relax — 评审修复循环比例化改造

**Status:** In Progress
**Added:** 2026-11-29
**Updated:** 2026-11-29
**Summary:** 评审修复循环比例化: 小额修复自查闭合+超线/blocker 复评+闸门机检
**Topics:** dev-review-loop-relax

## 本篇只回答

本次评审流程改造的实施过程与状态记录; 方案结论与拍板单点在计划 [26-11-29-0135](plans/26-11-29-0135-plan-dev-review-loop-relax.html)。

## 原始请求

1. 「当前的code review流程太过拖沓,一个功能实现可能需要经过好几轮review,虽然确实会减少BUG,但太耗时,需要优化流程,可以考虑适当放宽。grilling然后出一个方案」
2. 「部分harness支持给之前的子智能体发消息重新唤醒,比如zcode,可以利用起来。但要为不支持此特性的harness兜底」
3. 「注意其它harness不一定使用SendMessage来唤醒,措辞不要写死」

## 思考过程与决策

grilling 14 问收敛, 拍板 D1-D12 单点在计划 [26-11-29-0135](plans/26-11-29-0135-plan-dev-review-loop-relax.html) §06。关键取舍:

- 痛点定位在修复循环扳机(任何新 diff 必重评一轮), 不动单批评审本身(首轮召回有价值);
- 阈值机械化选 pack 滚动快照机检而非自报声明制;
- 修查分离钉死「谁修谁不自查」, 补上委派工作流(修复子智能体实施)下 SKILL.md「修复一律主 agent 执行」的缺口;
- 子代理续跑用能力描述措辞(复用既有实例), 兜底 = 全新派遣 + 发现清单随包, 不写死宿主 API 名。

## 实现计划

批次表见计划 §04: B1 立项 → B2 review.pack 增量快照 → B3 提交闸门机检+守卫测试 → B4 SKILL.md ④⑤⑦ 修订 → B5 收尾(test.full+基线+kb.wrap)。载体: 本地分支 `review-loop-relax`(基于 develop 8f7468ac), 分批实施, 各批独立可验。

## 子任务状态表

| 步 | 内容 | 状态 |
|---|---|---|
| B1 | 立项计划件+任务档案 | Done(2026-11-29) |
| B2 | review.pack 增量快照+回显+超线红行 | Open |
| B3 | 提交闸门 `· 自查 <N> 行` 机检+守卫测试 | Open |
| B4 | SKILL.md ④⑤⑦ 修订 | Open |
| B5 | 收尾: test.full+基线切片+kb.wrap | Open |

## 进度日志

### R0 · 立档 (2026-11-29)

grilling 14 问收敛完毕(最近 40 批 24 批 ≥2 轮占 60%、blocker 全 0), D1-D12 全拍板无遗留; 计划件+档案建成, 本地分支 `review-loop-relax` 已开(基于 develop 8f7468ac)。
