# 7102 passed + 6 skipped —— WEBUI 用户页对端进度对齐 qB 一位小数截断口径(Windows 本机)

> 摘要: WEBUI 用户页对端进度对齐 qB 一位小数截断口径(Windows 本机)
> 基线时间: 2026-12-01 00:56

## 验收数字

- `TOTAL                                                31666  31666     0%` —— src 覆盖率总量行(本切片 Windows 本机实测;
  coverage-xdist-zero 形态同前; 缺口净额 = 31666 − 31666 = **0**)
- 汇总行: `7102 passed, 6 skipped in 269.81s (0:04:29)` —— `test.full` 实测誊写, 退出码 0 全绿
- 环境: Windows 本机(非 Linux Docker testbed); `[ok] test.full (271.0s)`, 经项目 task id 运行
- 平台口径: 上片 26-11-30-0107 亦为 Windows 本机; Linux 侧本轮未重测, 不混采

## 本改动面

- 根因: 07/08/09 变体与经典 drawerPeerRows 四处行装配一律 `Math.round(progress * 100)`, 0.998 被抬成 100;
  qB 自身用户页走一位小数截断(99.8%), [0.995,1) 整段假 100
- 修法: `reg.peers.progressPct` 单点(qB 字符串指数移位截断 + 上界钳 100 + 空值/负值归零), 四处全接线;
  `_raw.progress` 排序原值零改动
- 守阵: 静态接线钉四处调用与旧 Math.round 零残留; node 电池真跑 0.998→99.8 / 0.9985→99.8 /
  0.009→0.8(直接乘 10 会错进)/ 1→100 / 空值负 NaN 归零 / >1 钳 100
- 评审两轮: 首轮 1 minor(守阵六件声明与五件断言不一致)已修, 复评零发现, 零 actionable;
  `ship.gate` 两次全绿(评审前置与复评前置)
