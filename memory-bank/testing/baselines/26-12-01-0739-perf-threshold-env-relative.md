# 7098 passed + 8 skipped —— A4 组图阈值环境相对化改造全量复核

> 摘要: A4 组图阈值环境相对化改造全量复核
> 基线时间: 2026-12-01 07:39

## 验收数字

- `TOTAL                                                31666  31666     0%` —— src 覆盖率总量行(Windows 本机实测,
  coverage-xdist-zero 形态同前; 缺口净额 = 31666 − 31666 = **0**)
- 汇总行: `7098 passed, 8 skipped in 168.77s (0:02:48)` —— `test.full` 实测誊写, 退出码 0 全绿
- 环境: Windows 本机(环境2 C盘机); `[ok] test.full (170.1s)`, 经项目 task id 运行; 上片 26-12-01-0532
  亦为 Windows 本机, Linux 侧本轮未重测, 不混采
- 定向复验: `test.one` 串行 -n 0 全文件 5 passed in 86.57s —— 组图活跃温态 p95 254.99ms / 相对线
  458ms(基准 150 x 系数 3.05, 定标中位 244.1ms), 组图空闲 265.79ms / 782ms(250 x 3.13, 中位 250.2ms),
  单种活跃 8.80ms / 空闲 9.03ms(线 100 不缩放), 定标稳定性两轮系数 2.99/2.93(偏差 1.02x)

## 本改动面

- `tests/unit/test_traffic_qb_bucket_cache_perf.py`: `_warm_p95_best_of_3` 收口环境相对化 —— 组图两形态传
  自身温态 `_beat` 作同形定标脉冲(12 拍中位 / 标定参考 80ms, 系数夹 [1,5], 越界只打印不判), 基准线
  150/250 取代 26-11-28 临时 600; 单种两形态无跨机失真, 线 100 不缩放; 线值抬升历史留作废弃记录;
  新增 `test_a4_calibration_stability` 钉夹逼/越界/幂等与真脉冲两轮偏差 <=1.5x
- `memory-bank/issues/26-11-28-0521-perf-perf-threshold-env-relative.html`: 复验结论与实际修法/验证方式/
  测试数字回写, 状态随本专题入库
- 闸门: `kb.check` / `doc.caps` 无硬违规; 评审结论与提交信息见同专题提交 trailer
