# flaky 台账

> 摘要: flaky / 恒红测试候选的**登记单点** —— 用例名 / 根因类目 / 状态 / 处置 / 日期; 每轮冒头先对表归因再修, retry 不是修复。
> 触发: flaky, 台账, 恒红, 日期炸弹, 端口碰撞, timing flake, 登记候选, 归因, 巡检, skip 清单, retries, 探测器

> 口径单点: 计划 [26-11-05-0118](../plans/26-11-05-0118-plan-flaky-test-governance.html) §03(根因类目十类)§06 D5/D9。
> **retry 不是修复**: pytest 主套件 reruns 恒 0; e2e CI `retries:1` 只是**探测器**(Playwright 报 flaky
> 的用例当场记进本台账并当场修)。修不了的走 skip(reason + issue 入池), 不养隔离区。
> **登记纪律**: 新增一行 = 用例名 + 根因类目(对 §03 十类; 冒出无主类目先补类目再登记) + 状态 + 处置 + 日期;
> 修完当场翻状态留一行去向( issue 链接/基线切片)。本台账只管**登记与状态**, 不承载修法细节(归计划/档案)。
**Refs:** memory-bank/issues/26-11-11-0633-bug-webui-flags-boot-resilience.html

## 台账

| 用例 | 根因类目 | 状态 | 处置 | 登记日期 |
|---|---|---|---|---|
| `e2e/views.spec.mjs` 「种子页筛选器有数据」双皮肤**恒红** —— relocate kind 恒空(桩数据缺该类目), 不进 fast | 共享状态(桩数据缺口) | Open | 已入池 [26-11-06-0330](../issues/26-11-06-0330-test-e2e-views-relocate-kind-empty.html) | 2026-11-05 |
| `tests/unit/test_web_commands_reannounce.py::test_reannounce_register_immediate_verdicts_and_deadline` —— 批5 闸门(test.full)红 1 次, 单跑 2 绿, 复跑闸门全绿(2026-11-29); 未稳定复现, 根因类目待采样归因(先按并发/竞态候选登记) | 待采样归因(并发/竞态候选) | Open | 留观察: 周巡检/后续闸门再冒头时采样归因再修(retry 不是修复); 2026-11-30 巡检采样 15 轮全绿(test.one 单跑 10/10 + test.random-order `-k reannounce` 5/5 轮, 21 例/轮), 未复现, 维持留观察; 去向 [26-11-29-2032](../issues/26-11-29-2032-docs-doc-drift-slimming-residual.html) 条 7 | 2026-11-29 |
| `.commands/my-commit-flow/scripts/test_pipeline.py::RunGatesTest::test_changed_shards_execute_without_truncation` —— ship.gate 引擎整包(724 例/291s 高负载)偶红 1 次, 出参首字节被吃(`atch/f028` vs `batch/f000`), 单跑 4/4 + 整包 `-n 8` 85/85 全绿, 未稳定复现; 与本次提速改动无因果(`_pipeline.py` 未改, 测试用构造 gate 不读配置) | 待采样归因(并发/竞态候选, 高负载子进程分片) | Open | 留观察: 周巡检/后续闸门再冒头时采样归因再修(retry 不是修复); 首次冒头 2026-11-30 提速改造验收 | 2026-11-30 |
| `tests/unit/test_sidefx.py::test_sidefx_ram_scratch_allowed_and_outside` —— 提交闸门 recorder 族重跑(`test.one -- tests/unit/test_sidefx.py`)偶红 1 次, SYMLINK `Z:/R/qbt-fake/rm04/link` 判越界断言失败; 根因 = `_norm_path` 走 `os.path.realpath`, `RAM_SCRATCH_ROOTS`(`R:\qbt-fake`/`Z:\R\qbt-fake`)依赖映射盘存在, 盘符不可用时 realpath 退回原样导致根与目标归一无共同前缀; 单跑 1/1 + 整文件 3 次 13/13 全绿, 未稳定复现; 与本次提速改动无因果(本文件仅加 2 条 slow marker, 未触及该用例/判定逻辑) | platform(环境态映射盘 × realpath 归一失配) | Open | 留观察: 周巡检/后续闸门再冒头时采样归因再修(retry 不是修复); 首次冒头 2026-11-30 提速改造提交闸门 | 2026-11-30 |
| `e2e/drawer-content-dt11-sticky` prism/atlas + `e2e/drawer-peers-sticky-flush` prism/atlas × dt07/dt09 —— 6 条 `gapAboveHead` 期望 ≤1 实得 2（1px 取整噪声 × 5s 轮询 tick 撞 rAF 测量），S4 全量轮(742 例)冒头；三轮定向复跑签名逐字一致 | time(边界/粒度)(几何守阵 ±1px 测量口径 × 入场动画残影) | Done | 存量 flaky 再冒头，非 S4 回归：相关变体/CSS 均不在 S4 diff（`git diff 736ba7964 -- tests/e2e/` 0 行），历史已定性见 `kb.pit show sticky-scrollpad-inset`:14 与 [26-10-13-1039](../tasks/26-10-13-1039-webui-detail-table-rebuild.md):129(:138)；独立验证四轮签名+diff 面证据见 [26-12-04-0225 S4 基线切片](baselines/26-12-04-0225-webui-design-root-cause.md)；如需消噪另立测试基建项(阈值 ±2px 或测量期冻结轮询)，非本批范围 | 2026-12-04 |
| `e2e/drawer-dock-stability` flux S-A 首开遮挡 —— 行让位落点偏差 28px，S4 全量轮冒头；同签名已于 11-15 产品侧修复过一轮 | platform(环境敏感几何判据 × 窗口化陈旧行高) | Done | 存量 flaky 再冒头，非 S4 回归：S4 未碰 dock/row-window 代码(state.js 本批仅第 564 行标签 placeholder 文案)，历史去向 [26-11-14-1323](../issues/26-11-14-1323-bug-drawer-dock-flux-fullspec-flake.html) → [26-11-15-0332](../issues/26-11-15-0332-bug-webui-rowwin-stale-rowh-scroll-jump.html)；本轮签名与 11-15 修前同族，环境敏感噪声 | 2026-12-04 |
| `e2e/menus` prism CTX-reopen(vm.subMenu 未复位) + `e2e/multiselect-shows` CTX-03 clickRow 被 `.ctx-menu pop-enter-active` 拦截 —— 2 条动画/计时器竞速，S4 全量轮冒头；multiselect 失败皮肤跨四轮翻转(atlas→prism→atlas) | async-wait/时序(菜单计时器竞速 × click-landing) | Done | 存量 flaky 再冒头，非 S4 回归：菜单状态复位/clickRow 代码不在 S4 diff；历史定性见 [26-10-06-1717](../issues/26-10-06-1717-question-webui-wide-row-click-landing.html):79(spec 自身标注存量 flaky)与 [smoke.md](smoke.md)；multiselect 皮肤翻转是非确定性直接证据 | 2026-12-04 |
| `tests/unit/test_web_admin.py::test_webui_module_bind_diagnosis_block_when_port_taken` —— ship.gate 评审预跑(test.full 并发全量)红 1 次, 单跑 3 绿, 未稳定复现; 闸门输出只留末 20 行, 失败明细未采到, 根因类目待采样归因(用例本身测端口被占, 先按端口/资源候选登记); 与同批改动无因果(该批只改提交闸门 kb.gate 与其守卫, 未触 WEB UI 与本用例) | 待采样归因(端口/资源候选) | Open | 留观察: 周巡检/后续闸门再冒头时采样归因再修(retry 不是修复); 首次冒头 2026-12-12 提交闸门假红修复(issue [26-12-12-1310](../issues/26-12-12-1310-bug-kb-gate-merge-rerun-false-red.html))的评审预跑 | 2026-12-12 |
| `.commands/host/scripts/test_host_daemon.py::WindowsPipeTest::test_handle_connection_error_branches` + `::test_pipe_roundtrip_rejects_foreign_owner` + `.commands/host/scripts/test_host_integration.py::RealPipeIntegrationTest::test_concurrent_wait_block_does_not_block_recursion_reject` + `.commands/host/scripts/test_host_cli.py::test_real_pipe_control_roundtrip` —— ship.commit 闸门四次各红一条(1 failed/276~1338 passed), 单跑全绿; 根因: 客户端 connect 即 close, 服务端 ConnectNamedPipe 撞 WinError 232 只记日志重试不计 served_count, max_connections 精确计数用例等不到收尾 | time(边界/粒度)(命名管道 accept 竞态 × 高负载) | Done | 已修(2026-12-19): 探活从 connect-then-close 统一改为发协议层非法 op 并等 bad_request 回帧, 真实帧被 handle_connection 接纳后才计连接, 不再被 232 丢; 去向 [26-12-19-0842](../issues/26-12-19-0842-test-host-test-load-flake.html) + task [26-12-19-0838](../tasks/26-12-19-0838-dev-host-flaky-tests.yaml); 验证三个改动文件连跑 5 轮 60 passed/轮 | 2026-12-19 |
| `.commands/host/scripts/test_host_executor.py::ExecuteTest::test_timeout_kills_process_tree` —— ship.commit 闸门报「子进程未在 10.0s 内写入 pid 文件」, 单跑绿(10.08s); 同签名见 26-12-19-0140 验收报告 XF4A-VHPN。根因: 两级 python + cmd.exe 冷启动在满载机上超过 2.5s 作业超时, 进程写 pid 前被强杀 | time(边界/粒度)(进程冷启动 × 作业超时窗口过窄) | Done | 已修(2026-12-19): 作业超时 2.5s→10s, pid 等待/wall 上限同步放宽, 仍严格验超时强杀; 去向 [26-12-19-0842](../issues/26-12-19-0842-test-host-test-load-flake.html); 验证 host 包 277 passed | 2026-12-19 |
| `.commands/git/scripts/test_git_pkg.py::CliFailfastTest::test_no_config_exits_nonzero_with_recommendation` —— ship.gate 预跑(`test.pkg.scoped --full`, 1338 例)偶红: `subprocess.TimeoutExpired ... timed out after 25 seconds`, 单跑 8/8 绿(1.95s); 根因: 未配置落点时 backup.py 走 `_drive_types()` 探盘, PowerShell Get-CimInstance 自带 30s 超时, 高负载下 25s 外窗先到 | time(边界/粒度)(外部探盘超时 × 测试外窗过窄) | Done | 已修(2026-12-19): 测试外窗 25s→60s(仍大于脚本 30s 内建超时, 断言强度不变); 去向 task [26-12-19-0838](../tasks/26-12-19-0838-dev-host-flaky-tests.yaml); 验证该文件 8 passed | 2026-12-19 |
| `.commands/host/scripts/test_host_service.py::ValidationTest::test_startup_marks_unfinished_interrupted` —— ship.commit 合并远端后复跑闸门偶红: `r["elapsed"]` 与 `self.service._clock()-102.0` 差 1.96s 超过 delta=0.5, 单跑 19 passed; 根因: 默认 time.time 在 startup 与断言两次读取间被高负载拉开 | time(边界/粒度)(真实时钟双读 × 高负载) | Done | 已修(2026-12-19): 该用例把 service._clock 钉为常量 200.0, elapsed 仍严格验 started_at=102 到 startup 的差; 去向 task [26-12-19-0838](../tasks/26-12-19-0838-dev-host-flaky-tests.yaml); 验证该文件 19 passed / 7 subtests | 2026-12-19 |
| `tests/unit/test_utils_open_path_isolated.py::test_open_path_isolated_deadline_stops_fallback_chain` —— 2026-12-20 批 dd59cda4fa5c 收尾闸门预跑红 1 次(1 failed / 7995 passed / 9 skipped), 单文件复跑 5 次全绿; shell_timeout=0.01 与 Shell 段耗时 0.009s 贴边 | time(边界/粒度)(10ms deadline 窗口 × Shell 段耗时贴边) | Open | 已入池 [26-12-21-1856](../issues/26-12-21-1856-test-test-open-path-isolated-deadline-flaky.html) | 2026-12-21 |
| `tests/unit/test_kb_pit_index.py::test_full_rebuild_under_two_seconds` —— 2026-12-22 批 5b76c76c 提交闸门 test.full(collect 轮, xdist -n8 + coverage 插桩)多次红: 真仓 859 条全量重建 3 次 min 12~15s > 插桩预算 8s; 单跑/无插桩约 1.3s/次绿; 根因: 插桩预算 8s 在满负载并发闸门下低于噪声底(历史记录曾 6.2s 抖动) | time(边界/粒度)(插桩预算 × 满负载并发闸门) | Open | 留观察: 周巡检/后续闸门再冒头时采样归因; 需拍板放宽插桩预算或改无插桩判据(retry 不是修复) | 2026-12-22 |
| `.commands/my-commit-flow/scripts/test_pipeline.py::RunGatesTest::test_timeout_is_failure` + `SmokeSafetyTest::test_safety_filter_drops_parameterless_action_scripts` —— 2026-12-22 批 5b76c76c 提交闸门 test.pkg.scoped 并集跑多次红: 超时杀进程后临时目录清理 `PermissionError: [WinError 32]`(另一个程序正在使用此文件), 单跑/空载整包 465 passed 绿; 根因: Windows 进程被杀后 cwd/句柄释放延迟 × 高负载下 taskkill 收尸慢 | platform(Windows 进程收尸/句柄释放延迟 × 高负载) | Open | 留观察: 周巡检/后续闸门再冒头时采样归因再修(retry 不是修复) | 2026-12-22 |
| `tests/unit/test_web_keys.py::test_drain_web_commands_bulk_skip_check_gated` —— 2026-12-22 批 5b76c76c 提交闸门 test.full 偶红: `KeyError: 'bg2'`(consume_commands 后 results 无该条), 单跑 1 passed(0.30s); 根因待采样归因(并发/竞态候选: drain 分派与断言时序) | 并发/竞态(候选, 待采样归因) | Open | 留观察: 周巡检/后续闸门再冒头时采样归因再修(retry 不是修复) | 2026-12-22 |

> 已外迁: 近期 flaky 案例登记行(2026-11-15 ~ 11-18, 5 条) → [attachments/flaky-ledger-cases-archive.md](attachments/flaky-ledger-cases-archive.md)(2026-11-22 cap 清零)
> 已外迁: 2026-11-05 ~ 11-11 已结登记行(9 条) → [attachments/flaky-ledger-cases-archive.md](attachments/flaky-ledger-cases-archive.md)(2026-12-06 cap 清理; Open 行留主档)
> 已外迁: 2026-11-12 ~ 11-15 已结登记行(4 条) → [attachments/flaky-ledger-cases-archive.md](attachments/flaky-ledger-cases-archive.md)(2026-12-15 cap 清理; Open 行留主档)

> 状态词与四形态 5 词表同源: `Open` → `In Progress` → `Done` | `Dropped`。

## 巡检约定(S6 周巡检 job 引用)

**巡检入口单点**: `commands run test.random-order`(pytest-randomly 随机序采样; 主套件默认顺序
不受影响 —— 插件在 pyproject [tool.pytest.ini_options] addopts 以 `-p no:randomly` 整体禁用, 只在该入口经 `-o addopts=`
替换加载)。每轮头部打印 `--randomly-seed=<N>` 可复现; 红灯固定 seed 复现归因后登记本台账,
reruns 不是修复(`-- --samples N` 多轮统计采样)。

周巡检除随机序本身外, **顺带过两遍清单**, 偏离即红/登记:

1. **skip 清单**: 全库 `skip` 必须**带 reason + issue**(入池链接); 裸 skip(无 reason 或无 issue)按
   D5 口径当场补或当场修 —— 扫法: `grep -rn "test.skip\|pytest.skip\|skipif" tests/ e2e/` 对本台账核对
   (issue 链接逐条可 grep `issues/` 验存在)。
2. **本台账条目**: 逐条核状态 —— `Open` 超两周未动升优先级或显式 Dropped(写明理由);
   `Done` 的抽查一遍去向链接(基线切片/issue)未断; CI 探测器(retries:1)报出的 flaky 标记
   当场登记进台账并当场修(见上口径)。
