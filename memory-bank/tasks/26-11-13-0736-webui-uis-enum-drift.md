# 26-11-13-webui-uis-enum-drift — web_shortcuts UIS 三皮肤旧枚举收编 webui_helpers._UI_ALL 单点(issue 26-11-13-0443)

**Status:** In Progress
**Added:** 2026-11-13 07:36
**Updated:** 2026-11-13 07:36
**Summary:** web_shortcuts UIS 三皮肤旧枚举收编 webui_helpers._UI_ALL 单点(issue 26-11-13-0443)
**Topics:** webui-uis-enum-drift
**Refs:** memory-bank/issues/26-11-13-0443-test-webui-uis-enum-drift.html, memory-bank/tasks/26-11-12-0523-webui-kbd-hints.md, memory-bank/issues/26-11-13-0744-test-webui-shortcuts-drawer-inline-skins.html, memory-bank/issues/26-11-13-0745-docs-webui-tests-three-manifest-phrase-drift.html

## 本篇只回答

issue 26-11-13-0443(UIS 三皮肤旧枚举 vs `_UI_ALL` 四皮肤现口径漂移)是怎么修的、修到什么程度:修法取舍、消费面取证修正、评审循环与验证数字。

## 原始请求

1. 用户指派:`fix memory-bank/issues/26-11-13-0443-test-webui-uis-enum-drift.html`(单轮,无计划文档;认领 = 用户指派,合法)。

## 思考过程与决策

- **修法取舍**:issue §03 三选项(引用对齐 / 原地补 flux / 原地补+注记)中取「彻底去名」—— 删除 `web_shortcuts_support.py` 的 `UIS` 枚举,三个消费方改 `from webui_helpers import _UI_ALL` 直连单点。理由:仓库既有惯例是消费方直连 `webui_helpers._UI_ALL`(webui_dom_panel_support 同型),保留 `UIS = _UI_ALL` 别名会留下第二种词汇,与「口径单点」文化相悖。
- **消费面取证修正**:issue §02 称 cursor/drawer「不受本次枚举影响面」不实 —— `for ui in UIS` 循环共三处(registry:141 / cursor:481 / drawer:857,取证 2026-11-13),cursor/drawer 一并扩面。扩面前逐条预核 flux 静态面成立:tpl-manifest 挂 shortcuts.js(idx 75)先于 app.js(idx 79);views.css 含 `--sel-bg` 令牌族 / 左色条并列规则 / `.member-row position: relative`;dialogs.css 含 dock 动画裁剪与退场 absolute 底缘锚定 —— 纯扩面,无真实差异(issue §03 预判成立,未另立缺陷)。
- **连带如实更新**:测试 `test_mount_pairing_three_shells` → `test_mount_pairing_all_shells`(头部测试计划条目同步);三处循环周边「三皮肤」文案 → 「四皮肤」。
- **范围守恒**:drawer 另三处内联硬编码 `("atlas", "console", "prism")` 循环(lines 280/374/701,实测)是同类漂移的相邻面,超出本 issue 范围未动,已在 issue 正文留痕;是否入池等用户拍板。
- **环境坑复发**:收尾闸门预跑踩坑档 `pitfalls/testing/env3-test-run-prereqs.md`(node PATH 只做了会话级前插),r4 电池 69 条「无 node」环境态假红;带 `PATH="$HOME/.local/node/bin:$PATH"` 前置复跑全绿,复发 +1 已回写坑档。

## 实现计划

总体思路(单轮小修,无计划文档):①支撑模块删枚举留注记 → ②三消费方接线改名 → ③周边文案如实更新 → ④定向测试验证 → ⑤issue 翻 Done + 正文补实际修法 → ⑥评审循环 → ⑦收尾 DoD(坑档/立档/基线/切片)。

## 子任务状态表

| 步 | 内容 | 状态 |
|---|---|---|
| 1 | web_shortcuts_support.py 删 UIS 枚举留单点注记 | Done(2026-11-13) |
| 2 | registry/cursor/drawer 三消费方 `from webui_helpers import _UI_ALL` 接线 | Done(2026-11-13) |
| 3 | test_mount_pairing_all_shells 改名 + 「三皮肤→四皮肤」文案如实更新 | Done(2026-11-13) |
| 4 | 定向验证:test.one 四件 36 passed(flux 支全绿) | Done(2026-11-13) |
| 5 | issue 翻 Done(kb.status)+ 正文补实际修法/验证 | Done(2026-11-13) |
| 6 | 评审循环 R1(4 发现全修)→ R2(零发现)→ R3 坑档增量复评(零发现) | Done(2026-11-13) |
| 7 | 收尾 DoD:坑档复发+1 / 立档 / test.full+基线切片 / kb.wrap | Done(2026-11-13) |

## 进度日志

### R0 · 立档 (2026-11-13)

用户指派修复 issue 26-11-13-0443(单轮)。修复 + 验证 + issue 翻 Done 完成;评审三轮:R1 全能档单代理 4 发现(minor ×4,`review.check` 4/4 过检)全修,R2 复评零发现 4/4 落实,R3 坑档增量复评零发现(基哈希 d01d64368b74);收尾 DoD 完成:坑档 `env3-test-run-prereqs` 复发+1 + `kb.index` 再生、本档案立档(阈值第 2 条:改动 ≥3 源文件)、test.full 实测 6084 passed + 19 skipped 覆盖 99%(基线切片 26-11-13-0715,较 0629 +3: +1 TZ 批守阵用例、+2 跨 clone 环境差异带,零新增用例零回归)、会话切片 26-11-13-0716。**待用户「提交」指令**;入池候选两组待拍板(drawer 三处内联硬编码三皮肤循环 lines 280/374/701 / engine 头部同款旧导语,均为相邻面非本件范围)。

- 2026-11-13 07:46 R0 后续: 用户拍板「入池」—— 两组入池候选建件: 26-11-13-0744-test(drawer 三处内联硬编码三皮肤循环 flux 不覆盖) 与 26-11-13-0745-docs(「三份 tpl-manifest」旧口径残留, 建件清点扩至 dom_panel_dialogs/traffic 两文件 4 处, 4 文件 5 处一次记全), 均 Open、双链到本档案、挂专题 webui-uis-enum-drift
- 2026-11-13 08:15 R1: 用户指派修复 issue 26-11-13-0744(drawer 三处内联硬编码三皮肤循环, 本专题第二笔)。三处循环(280/374/701)收编 `for ui in _UI_ALL` 单点, flux 三断言面(FX-29 遮罩/胶囊、grip 三判据、D3 窄屏五判据)扩面前逐条预核成立, 纯扩面无真实差异未另立缺陷; 周边「三皮肤」文案如实改「四皮肤」(docstring×4/注释×6/断言消息×1)。验证: test.one drawer 17 passed + shortcuts 四件 36 passed; test.full 6084+19 覆盖 99%(基线切片 26-11-13-0809, 较 0715 零差)。评审三轮: R1 全能档单代理零发现; issue 翻 Done+正文补实际修法后触发 R2 —— 1 minor(实际修法段计数 docstring×3/注释×4 与 diff 实况 11 处不符, 引文过检 PASS 后当场修, 三处文档同步: issue HTML/基线切片 0809/本档案); R3 零发现出口(检 1/1, 修 1, 基 30e20c5c617e)。改 1 源文件未达立档阈值, 进度并入本档案, 随本专题入库。

- 2026-11-13 08:19 修 issue 26-11-13-0744: drawer 三处内联硬编码三皮肤循环收编 _UI_ALL 单点(flux 进守阵), 验证 test.full 6084+19 覆盖 99%(基线 0809 零差), 评审三轮 R2 修 1 计数 minor 出口零发现; issue 翻 Done, 基线切片 0809+会话切片随本专题入库

- 2026-11-13 08:12 修复 issue 26-11-13-0745: tests 守阵「三份 tpl-manifest」旧口径 4 文件 5 处改「全部皮肤(_UI_ALL / webui_helpers._UI_ALL)」(engine:5 照 0443 registry 同款, dom_panel_dialogs/traffic 各按语境), test.one 三件 32 passed + grep 全 tests/ 清零, issue 翻 Done; 评审 1 轮全能档零发现(基 af808bd17dd2); 相邻面 src/qb_traffic_chart.js:50/94 生产注释同款 2 处用户拍板「一并修」(本 clone 当批修复, 见后续 R 行)

- 2026-11-13 23:07 issue 26-11-13-0745 收口: 相邻面 src/qb_traffic_chart.js:50/94 生产注释同款旧口径用户拍板一并修(50 行枚举漏 flux 修正并入全部皮肤括注/94 行最小改), grep 全 tests/+src/ 清零, test.full 重跑 6101+2 与 0816 基线逐位一致; 合流并行 0744 批(acc36968, 零代码交集)后复评 R2 零 actionable(基 c1c81a6184b2), 修复循环出口
