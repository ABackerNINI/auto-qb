# 26-10-01-test-coverage-uplift — 测试覆盖率提升分阶段计划

**Status:** Done
**Added:** 2026-10-01 22:15
**Updated:** 2026-10-04 05:53
**Summary:** 覆盖率提升计划 P0–P2 三阶段全部完成: 综合 90.83% → 99.06% (17,541/17,708 单位), tray/app.py 行覆盖 36% → 98.43%, hr 包 99.71%; 防回沉阈值 --cov-fail-under 抬至 98 (§5 实测−1 规则); 变异红验 25/25 精确还原; 计划转 Done, 基线切片 P0/P1/P2 各一份 (Linux 侧待补)。

**Topics:** test-coverage-uplift

**Refs:** memory-bank/plans/26-10-01-2157-plan-test-coverage-uplift.html, memory-bank/tasks/26-10-04-0613-test-ci-platform.md

## 原始请求

用户 (2026-10-01): 「目前的测试覆盖率90-91%左右, 需要提升, 写一份分阶段执行计划」。

## 思考过程与决策

- **先测后写**: 不凭印象排阶段, 先 `commands run test.full` 拿当前数字, 再 `coverage json` 导出逐文件聚合, 得到缺口总量 (1,030 行 + 595 分支出口 = 1,625 单位) 与分包/分文件分布。
- **单位经济学定目标**: 分母 17,718 (13,300 语句 + 4,418 分支出口), 每单位 ≈ +0.0056%; 93/95/96% 分别需 +385/+740/+917 单位 —— 据此把「提升到多少」翻译成可验收的单位数。
- **按形态分类而不是按包分类**: 四形态 (A 整块功能空洞 / B 错误分支长尾 / C GUI 主体 / D 入口壳) 决定手法与难度; A 类最优先 —— `versioning._migrate_hr_site_1_2` 整函数、`events.py` SSE 生成器等是「从没被测过」, 不是「测不到」。
- **tray (36%) 单列 P2**: 全仓最大单文件欠账 (277 单位), 但主体是 CustomTkinter/pystray widget, 治本要架构抽取 —— 本计划只做逻辑缝 + 逐块豁免, 治本另立项 (决策已写进计划 §3-P2)。
- **机制优先于意愿**: `--cov-fail-under` 阈值随阶段抬高 (92→94→95), 永远低于当期实测 1 个点 (给并行分支 partial ±1 留余量); `test.quick` 走 `--no-cov` 有意豁免, 提交闸门速度不变。

## 实现计划

单点在计划 HTML (**Refs**), 本档案不复述细节免得两处漂移。阶段闸门: P0 完成 = TOTAL ≥ 93% + A 类清零 + 阈值 92; P1 = ≥ 95% + hr ≥ 96% + 阈值 94; P2 = ≥ 96%± + tray ≥ 60% + 阈值 95, 之后计划转 Done。

## 子任务状态表

| 阶段 | 内容 | 状态 |
|---|---|---|
| P0 | 快赢轮: 纯逻辑 + A 类整块空洞 (T0.1–T0.7), 预估 +360 单位 → 93% | Done |
| P1 | 服务与路由层: hr 错误路径 + webui 二线 (T1.1–T1.4), 预估 +400 单位 → 95% | Done |
| P2 | 难点攻坚: tray 逻辑缝 + core 长尾 (T2.1–T2.3), 预估 +200 单位 → 96%± | Done |
| P3 | 防回沉机制: fail-under 阈值 / 基线切片 / 红验抽验 / 增量不欠账 (与 P0 同步落地) | Done |

## 进度日志

- **2026-10-01 21:57** 计划产出轮: sync 40334066 → test.full 实测基线 (1,924 passed + 3 skipped / 综合 90.83% / 27.4s, 与上基线 26-10-01-2145 持平) → coverage json 逐文件聚合 → 缺口四形态归类 → 计划 HTML 落盘 plans/26-10-01-2157 → 立档。执行轮待用户认领 (P0 的 T0.1–T0.7 为首批)。
- **2026-10-02 00:28** P0 快赢轮 (f6c3f239): T0.1–T0.7 落地, 目标文件清偿到 0 missing; 综合 90.83% → 93.24%, 红验 6/6, 阈值抬 92, 切片 26-10-02-0025-p0-coverage-uplift。
- **2026-10-02 02:06** P1 服务与路由层 (29f1841a): T1.1–T1.4 落地 (只改 tests/), 综合 93.24% → 96.49% (hr 包行覆盖 99.71%, +580 单位超预估), 红验 7/7, 阈值抬 94, 切片 26-10-02-0203-p1-coverage-uplift。
- **2026-10-02 03:37** P2-a 长尾清偿 (8b7831cd): T2.2+T2.3 core/modules + torrents + rules/actions, 96.49% → 97.53% (+186 单位), 红验 7/7 (含抓到一处假绿后收紧夹具)。
- **2026-10-02 04:18** P2-b tray 攻坚 (1c237504): T2.1 tests/test_tray.py 新建 (45 函数/59 例, headless 逻辑缝) + widget 主体 4 处逐块 pragma 豁免, tray 行覆盖 36% → 98.43%, 红验 5/5。
- **2026-10-02 04:26** P2-c 收尾 (本笔): test.full 复跑实测综合 **99.06%** (17,541/17,708 单位, 语句 13,201/13,284 · 分支 4,340/4,424; 2,278 passed + 3 skipped / 30.09+30.26s 两采样) → 阈值按计划 §5「实测 −1」单点规则抬 **94 → 98** (P2 DoD 字面预估档 95 按 96% 终点倒推, 实测已越过, 以 §5 为准), 抬后复跑全绿 → 切片 26-10-02-0426-p2-coverage-uplift → 计划 HTML 三处转 Done → 完成条目迁出 progress/implemented-testing.md → 本档案转 Done。
- **2026-10-04 05:53** 后遗症清偿(另立档案 `26-10-04-test-ci-platform`): 本档案 Summary 末句自记的「Linux 侧待补」正是缺口 —— 本计划新增的 Windows 分支用例(P1 的 `test_utils` Shell/PIDL/user32 组 + P2-b 的 `test_tray` `_set_windows_appid` 组, 外加 `test_ui::test_autostart_error_paths` 与 `test_expr_eval` 的 `exists` 真值)只在 Windows 侧验收, 推上 develop 后 **Linux CI 从 `41aa9f00` 起连红 10 条**。修法: 生产代码零改动, 4 个测试文件改成两平台同跑(POSIX 补 `ctypes.windll`/`WINFUNCTYPE` 门面 + `winreg` 替身 + 显式 `ntpath` + `exists` 真值改 `tmp_path`)。两侧实测: Linux 容器 **2440 passed + 6 skipped / 98.69%**(修前 10 failed / 98.04%), Windows **2442 passed + 4 skipped / 98.74%**。教训已入 `pitfalls/testing/patching.md`「复发 +1」。**本档案的完成口径从此改为「两侧都测」**(见 baseline.md 常驻警告)。
