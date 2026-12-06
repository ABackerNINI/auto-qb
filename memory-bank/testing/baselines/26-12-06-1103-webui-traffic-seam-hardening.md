# 7133 passed, 7 skipped —— WEBUI 流量图合并缝收口 S6 末态全量基线(Linux 本机侧)

> 摘要: WEBUI 流量图合并缝收口 S6 收口轮末态全量基线 —— Linux 本机 test.full 与 testbed test.linux 两侧分别实测, 均零失败
> 基线时间: 2026-12-06 11:03
**Refs:** memory-bank/tasks/26-11-26-0129-webui-traffic-seam-hardening.md

## 验收数字

- 汇总行(Linux 本机, `commands run test.full`): `7133 passed, 7 skipped, 1 warning in 349.83s (0:05:49)`
- TOTAL(Linux 本机): `  TOTAL                                                31850  31850     0%`
- 汇总行(testbed 侧, `commands run test.linux`): `7117 passed, 23 skipped, 2 warnings in 132.55s (0:02:12)`
- TOTAL(testbed 侧): `  TOTAL                                                31850  31850     0%`
- testbed 侧 2 warnings = `SyntaxWarning: invalid escape sequence '\P'`, 来自 `scripts/port_kill.py` 相关测试; 两侧均零 failed
- 环境: Linux 本机(`test.full`, 带覆盖率, 未手工设置 `TMPDIR`) + Docker testbed 常驻容器(`test.linux`, 32 核无配额); 两侧测量均经项目 task id 运行, 分别独立实测
- 侧别: **两侧都测了** —— Linux 本机侧与 testbed pytest 侧同轮实测, 各写自己一侧的 TOTAL, 不写对照表; **Windows 侧不可得**(本机无 D盘机/C盘机 EXE 环境), 如实声明; **两侧 passed 不可直接比较**, 读数字时按各自单侧快照对待
- 容器 e2e 数字不进基线口径: A 轮 744 总 / 720 passed / 0 failed / 24 skipped(43.3m); B 轮 744 / 719 / 1 / 24(43.3m), 唯一失败 `drawer-content-perf.spec.mjs:165` prism dt11 K2 长任务 <50ms 实测 50ms, A 轮同变体绿 = 边界计时假红, 非回归
- 范围: 分支 `local/traffic-seam-handover-r2` @ `a79c7e76`(B6-4b 复评收口 `a7c9373d` + A2 拍身份断段修复 `a79c7e76`, 均未推送), 测量时工作树净

## 本改动面

- B6-4b 复评收口(`a7c9373d`): spec 适配 F10-F13 复验四用例 ×3 / 节流强制 GET / 泵单测全绿; r1 评审两分面检 5/5、4 修 1 nit 留痕, 增量 28 行自查闭合(≤30 行, 零 blocker, 未触面)
- B6-4c 全量 e2e 与 A2 假红修复: testbed 全量两轮 A 轮零败 / B 轮单例边界计时假红; A2 案 `:1428` 三窗两轮全绿, 原失败 #2 消失, 原 #1(`main-table-pinned-matrix:366`)与 #3(`grid-stability:407`)两轮均未复现
- A2 拍身份断段修复(`a79c7e76`): 探针给 anim 对象赋 bid 拍身份、按 bid 断段、对 cut 段免验行程/帧数/墙钟但保留完整拍底线; 四轮评审三条 major 闭合(r2 两条 major / r3 F3 未闭合 / r4 零发现)
