# 7110 passed + 6 skipped —— 未开始种子整组移动误拦修复(Windows 本机)

> 摘要: 未开始种子摘组 + 原生 setLocation 延后执行 + 删链门豁免 + 两段回执(计划 26-12-01-0425 S1-S5, Windows 本机)
> 基线时间: 2026-12-01 05:15

## 验收数字

- `TOTAL                                                31803  31803     0%` —— src 覆盖率总量行(本切片 Windows 本机实测;
  coverage-xdist-zero 形态同前; 缺口净额 = 31803 − 31666 = **+137**, 分母随 11 条新守阵扩张;
  净额为正且 > +15, 按口径点名新进榜模块 = `tests/unit/test_relocate_never_started.py`
  (本专题新增 11 条守阵, 分母扩张非既有模块质量倒退))
- 汇总行: `7110 passed, 6 skipped in 264.05s (0:04:24)` —— `test.full` 实测誊写, 退出码 0 全绿
- 环境: Windows 本机(非 Linux Docker testbed); `[ok] test.full (265.3s)`, 经项目 task id 运行
- 平台口径: 上片 26-12-01-0056 亦为 Windows 本机; Linux 侧本轮未重测, 不混采

## 本改动面

- S1: 纯判据 `never_started_of`(progress==0 + 非 unwanted 声明文件原名与 .!qB 孪生全量 stat miss),
  三态收集复用 `_source_three_states`; fastresume 判据不采用(P1 实测排除); E2.2 完成但缺文件仍走 source_missing
- S2: `relocate_execute` 在幂等 skip 后按 GroupFacts 拆桶 —— 全未开始(含单成员)即时原生 setLocation,
  零 job/零闸门/零延后; 混合组只把其余成员交 evaluate_group_unit/_start_job
- S3: 待执行清单落 job.plan[\"deferred\"] 随 state_file 持久, 成功终态(direct / PHASE_DONE)补发,
  失败账不推进; 删链门成员集合 = hashes ∪ 待执行, 防 job 自锁
- S4: accepted/pending 回执桶独立计数, 终态经两段回执补发 started 结果; 单发/批量/规则三入口共用拆桶
- 守阵: 新增 `tests/unit/test_relocate_never_started.py` 11 条; 真机 RM04 风格用例需 qB 实例外部状态,
  本轮不引入, 留主 agent 验收
