# 26-11-30-test-speedup — 测试提速改造落地

**Status:** Done
**Added:** 2026-11-30 23:56
**Updated:** 2026-12-01 23:56
**Summary:** 测试提速改造落地: quick 分层 + 重测试按改动触发 + 调度 worksteal 定案; 13 项 grilling 决策, P1-P3 全 Done 并经主 agent 独立验收(见 kb.baseline), P4 CI 独立立项不在本计划
**Topics:** test-speedup
**Refs:** memory-bank/plans/26-11-30-2341-plan-test-speedup.html

## 本篇只回答

本档案只跟踪测试提速改造的执行进度(做到哪了); 方案与拍板取舍见计划件, 实测数字见基线切片。

## 原始请求

1. 「当前的开发流程瓶颈是跑测试, 需要的时间太久了, 调研一下业界成熟的方案, grilling 然后出一个改造方案」。
2. 必须使用 grilling skill, 按设计树逐轮拷问, 不拿可自查的事实回抛用户。
3. Q5: full 仍全量但加确认参数(如 `--reason`), 通常不跑 full、一般 quick。
4. Q6: CI 需参考历史改造文档, 不盲目改; 开源项目 GitHub 不限 CI 时间, 机器与本机不同, 参数不能随便加。
5. Q7: ASCII 全库扫描改成只扫改动文件, 存量按每文件记录而非总数。
6. Q9: 移出闸门的重测试按模块触发(改 core 则 core 的 slow/perf 重跑)。
7. Q11: 闸门已支持 changed 语义, 不要另造环境变量传清单。
8. 「写计划」: 把方案入库成计划件并拆档案。

## 思考过程与决策

- 瓶颈定位: 全量 quick 实测 256.53s, 非测试闸门合计约 46s; 最慢 40 例自身累计 435s —— 少数重测试 + 每次全量重复付账是真因, 与用例总数/并行度无关。
- full 与 quick 跑同一批 7104 例, 唯一差别是覆盖率插桩(~9%)。所以「移出重测试」必须落在 quick 的 marker 排除上, 否则名存实亡。
- 用 grilling skill 走了 5 轮设计树, 13 项 D 决策全部拍板; 详见计划 [26-11-30-2341-plan-test-speedup.html](../plans/26-11-30-2341-plan-test-speedup.html) §06。
- 关键纠正(自查得出, 不靠用户记忆): ① ASCII 守卫的 `FROZEN` 早已空清单, 三条判据里两条空转, 只改增量扫描不损语义; ② 闸门 `<changed:>` 语义已存在(`_pipeline.py`), 不必另造环境变量; ③ CI 加 xdist 被 `4b87b9b5` 否决、Windows runner 是 `a4d7d456` 特意加的 —— 原 Q6 推荐撤回改判为零改动。
- Q11 拷问守住一条: ASCII 的 pytest 测试分两类, 3 条真仓对账(慢, 36.48s)可移除, 10 条合成红验(毫秒级)是闸门逻辑退化唯一自检, 必须保留。用户「移除 pytest 测试」的措辞经确认收敛为「只移除对账」。

## 实现计划

按计划件四期推进: P1 quick 降时(marker 注册 + 打标 + 排除 + --reason + ASCII 增量闸门) → P2 分模块重跑映射 → P3 调度 A/B 实测 → P4 CI 独立立项(本计划不碰)。步骤与验收判据逐条见计划 §04。

## 模块→测试文件映射表 (P2)

重测试已从 quick 的 `-m "not real_machine and not slow and not perf"` 排除, 由下列显式映射在改动命中时单独重跑(闸门定义在 `.commands/my-commit-flow/.my-commit-flow.toml`)。**改 src 目录结构必须同步复核本表与闸门 match**(计划 §07「模块映射漂移」)。

| 改动路径(match) | 重跑测试文件 | marker / 跑法 |
|---|---|---|
| `src/auto_qb/core/modules/traffic_sample_agg.py` | `tests/unit/test_traffic_recovery_equivalence.py` | slow · `test.one`(内置 --no-cov, -n 0) |
| `src/auto_qb/core/modules/traffic_sample_mod.py` | 同上 | 同上 |
| `src/auto_qb/core/traffic_store.py` | 同上 | 同上 |
| `src/auto_qb/webui/server/traffic_qb.py` | `tests/unit/test_traffic_qb_bucket_cache_perf.py` | perf · `test.one`(必须 --no-cov: 整文件 `skipif(_COV_MEASURING)`) |
| `src/auto_qb/hr/ratelimit.py` | `tests/unit/test_hr_ratelimit.py` | slow · `test.one` |
| `src/auto_qb/hr/model.py` | 同上 | 同上 |
| `tests/unit/test_sidefx.py` | `tests/unit/test_sidefx.py` | slow(recorder 2 条) · 按测试文件本身命中 |
| `tests/unit/test_ascii_symbol_guard.py`、`tests/unit/_ascii_symbol_frozen.py` | `tests/unit/test_ascii_symbol_guard.py` | 10 条合成红验 · 按守阵文件本身命中 |

**ASCII 双层覆盖**: 增量闸门 `test.ascii -- <changed:**/*>` 每次提交只扫改动文件(毫秒级); 低频全库 `commands run test.ascii-full` 显式/周期扫 `SCAN_ROOTS` 全部文件, 闭合 P1 移除 3 条真仓对账后的兜底缺口(评审 F2)。两者共用 `_ascii_symbol_frozen.py` 常量与 `test_ascii_symbol_guard.py` 的 `_count_text` / `_findings`, 判据单点不复制。

## 子任务状态表

| 步 | 内容 | 状态 |
|---|---|---|
| 1 | 写计划件 + 任务档案(本轮) | Done(2026-11-30) |
| 2 | P1: marker 注册 + 五族打标 | Done(2026-11-30) |
| 3 | P1: quick 排除 marker + full --reason | Done(2026-11-30) |
| 4 | P1: ASCII 增量闸门 + 移除 3 条真仓对账 | Done(2026-11-30) |
| 5 | P2: 分模块→测试文件映射表 | Done(2026-11-30) |
| 6 | P3: worksteal / worker 数 A/B 实测 | Done(2026-11-30) |
| 7 | 总验收: quick ≤ 120s、降幅 ≥ 50%、覆盖率不变 | Done(2026-11-30, 主 agent 独立验收) |

<!-- 步 7 之后 P4(CI 提速)属独立立项, 不在本档案跟踪 -->

## 进度日志

### R0 · 立档 (2026-11-30)

完成 grilling 全流程(5 轮设计树, 13 项 D 决策), 逐条实测提交闸门耗时并产出耗时表, 调研业界四类成熟方案(pytest-testmon / pytest-split / xdist 调度 / 预测式选择)并核查其在本项目的适用性。据用户指令「写计划」创建本档案与计划件, 13 项决策与四期实施表已落盘。P1 起待执行。
review: 正确性面 3 条发现(major 2 / minor 1)全部引文校验 PASS 并采纳修复 —— F1(`-m` 覆盖 addopts 的 `not real_machine`)→ 合并表达式并在步骤3加 deselect 断言; F2(ASCII 全库兜底空头支票)→ P1 验收改为"未落地", P2 提升为必补低频全库命令; F3(D9 交叉引用不存在的映射表)→ 改指步骤5。增量 17 行(≤30 自查阈值), 无 blocker, 未触敏感面/红线 → 自查闭合。

- 2026-11-30 23:43 grilling 13 项决策收口, 计划件与任务档案已入库, P1 起待执行

### R1 · P1+P2 落地 (2026-11-30)

P1 四项 + P2 两项全部落地, 未提交(交主 agent 统一走评审+trailer)。关键口径守住: quick 的 `-m` 合并写全 `not real_machine and not slow and not perf`(命令行覆盖 addopts, 评审 F1); ASCII 只移除 3 条真仓对账、保留 10 条合成红验(评审 D11), 并补 `test.ascii-full` 低频全库兜底闭合 F2; A4 的 `pytestmark` 与原有 `skipif` 合并为 list 并保留 `# owner:` 行内标注(实测被平台守卫抓住并修绿); 不缩样本、不松判据、不静默重试、CI 零改动、零新依赖、覆盖率维持现状。

验收实测(均为本机单次/采样, 非平台常数): ① ASCII 守阵 `10 passed in 0.10s`; ② 全树 `--collect-only` 7031/7241(210 deselected), `tests/real/` 0 条、slow/perf 族 0 条; ③ `test.quick` 三次采样 78.57 / 89.05 / 100.34s, 中位数 89.05s、区间 78.6~100.3s, 三次均 `7028 passed, 3 skipped`(基线 256.53s, 降幅约 65%); ④ 两个 wrapper 自测合计 `17 passed`; ⑤ `kb.docmap` OK(1546 件文档 / 848 专题); ⑥ `test.ascii-full` 35.9s 全库 0 条新增。残余: P3 调度 A/B 与 P4 CI 独立立项不在本次范围(步骤 6/7 仍 Open)。

- 2026-11-30 P1+P2 落地完成: quick 89.05s 中位(降幅约 65%), ASCII 双层覆盖闭合, 未提交待统一评审

### R2 · 主 agent 独立验收 (2026-11-30)

不轻信实施自报, 独立重跑关键项: ① ASCII 守阵 `10 passed in 0.09s`; ② 两个 wrapper 自测 `17 passed in 0.34s`; ③ `--collect-only` 7031/7241(210 deselected) + `-m "slow or perf"` 单独 72 例 → real_machine/real 轨仍 deselect(F1 真落地); ④ `test.quick` 独立单跑 `7028 passed, 3 skipped in 110.29s`(降幅 57%, 达标 ≤120s 且 ≥50%; 比实施自报 89.05s 高是本机负载波动, 两次都落在区间内); ⑤ `kb.docmap` 全绿。总验收通过(步 7 Done)。

验收中 `ship.gate` 引擎整包(724 例/291s)偶红一次 `test_pipeline.py::test_changed_shards_execute_without_truncation`(出参首字节被吃); 判别: 干净 HEAD 1 passed、当前树单跑 4/4、整包 `-n 8` 85/85 全绿, 非本次改动引入( `_pipeline.py` 未改、测试用构造 gate 不读配置), 属高负载子进程分片 flaky, 已登记 flaky-ledger(Open, 待采样归因)。P3/P4 按下轮推进。

### R3 · P1+P2 评审提交 (2026-11-30)

三面评审(r4)交件 4 条(正确性 1 major + 测试缺口 2 minor + 1 nit), 引文全 PASS, 全部裁决修复: F1 = 前轮明列却漏改的 5 处无参 `commands run test.full` 活指令(README/README 开发段、memory-bank SKILL、pytest-coverage SKILL、mutation-testing SKILL、wrap_session.py), 统一补 `--reason "<理由>"`; F2/F3/F4 = 恢复 collect_files 实收断言 + 补全库兜底分支自测 + 补纯空白理由拒跑自测。修复后增量 60 行 > 30 阈值, 重派 r5 rereview 三面零发现(4 条全闭合、无新增、无回退)。counts = 修 4 / 入池 0 / 检 4/4 / 轮 2。列: r1/r2 为批次重建前遗留的僵尸轮(交件丢失、verify 缺失), 如实标 void; r3 因 pre 首行写成 `[PASS]` 被判红作废。
提交前 `ship.commit` 两度被闸: ① recorder 族重跑 `test_sidefx.py::test_sidefx_ram_scratch_allowed_and_outside` 偶红 1 次(SYMLINK `Z:/R/qbt-fake/...` 判越界), 判别 = `_norm_path` 的 realpath 依赖 `RAM_SCRATCH_ROOTS` 映射盘存在、盘符不可用时归一无共同前缀, 单跑 1/1 + 整文件 3 次 13/13 全绿、与本次改动无因果(本文件仅加 2 条 slow marker), 登记 flaky-ledger(Open) 后重跑; ② Review 留痕闸要求 >400 行批带 `· 派发 ≥2`, 补 `· 派发 3`。第三次提交成功 `6a98a6c6`(Review: 659 行 · blocker 0 · 修 4 · 入池 0 · 检 4/4 · 轮 2 · 派发 3 · 基 c6374ef47104)。

### R4 · P3 调度 A/B 实测与定案 (2026-11-30)

空载(32 逻辑核 / CPU 2.7% / 可用 5.8GB)同负载, quick 套件 `7030 passed, 3 skipped`, pytest 汇总墙时两~三采中位数:

| 配置 | 采样(s) | 中位(s) | vs load -n8 |
|---|---|---|---|
| load -n8(现行) | 70.41 / 70.72 | 70.6 | 基准 |
| worksteal -n8 | 60.13 / 61.42 / 61.40 | 61.4 | -13% |
| worksteal -n12 | 59.59 / 60.13 / 60.23 | 60.1 | -15% |
| load -n12 | 66.41 / 66.49 | 66.5 | -6% |
| load -n16 | 73.28 / 74.34 | 73.8 | +5%(更慢) |

结论: worksteal 调度显著优于 load(-13%~-15%); worksteal 下 n8 与 n12 差 1.3s 在噪声内, 取 **worksteal + n8**(最小改动、收益近最优、保留回退位)。落地方式 = 只在 `.commands/test/config.toml` 的 test.quick run 行加 `--dist=worksteal`, **不动 pyproject addopts**(full/CI 共用入口, D6 CI 零改动) —— full 与 CI 仍走默认 load -n8; 回退位 = 删该 flag。验证 `commands run test.quick` 经引擎 62.03s / 7030 passed。P4(CI 提速)独立立项, 不在本档案。
