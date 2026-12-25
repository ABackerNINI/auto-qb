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
| `.commands/my-commit-flow/scripts/test_pipeline.py::RunGatesTest::test_changed_shards_execute_without_truncation` —— ship.gate 引擎整包(724 例/291s 高负载)偶红 1 次, 出参首字节被吃(`atch/f028` vs `batch/f000`), 单跑 4/4 + 整包 `-n 8` 85/85 全绿, 未稳定复现; 与本次提速改动无因果(`_pipeline.py` 未改, 测试用构造 gate 不读配置) | 待采样归因(并发/竞态候选, 高负载子进程分片) | Open | 留观察: 周巡检/后续闸门再冒头时采样归因再修(retry 不是修复); 首次冒头 2026-11-30 提速改造验收 | 2026-11-30 |
| `tests/unit/test_web_admin.py::test_webui_module_bind_diagnosis_block_when_port_taken` —— ship.gate 评审预跑(test.full 并发全量)红 1 次, 单跑 3 绿, 未稳定复现; 闸门输出只留末 20 行, 失败明细未采到, 根因类目待采样归因(用例本身测端口被占, 先按端口/资源候选登记); 与同批改动无因果(该批只改提交闸门 kb.gate 与其守卫, 未触 WEB UI 与本用例) | 待采样归因(端口/资源候选) | Open | 留观察: 周巡检/后续闸门再冒头时采样归因再修(retry 不是修复); 首次冒头 2026-12-12 提交闸门假红修复(issue [26-12-12-1310](../issues/26-12-12-1310-bug-kb-gate-merge-rerun-false-red.html))的评审预跑 | 2026-12-12 |
| `tests/unit/test_utils_open_path_isolated.py::test_open_path_isolated_deadline_stops_fallback_chain` —— 2026-12-20 批 dd59cda4fa5c 收尾闸门预跑红 1 次(1 failed / 7995 passed / 9 skipped), 单文件复跑 5 次全绿; shell_timeout=0.01 与 Shell 段耗时 0.009s 贴边 | time(边界/粒度)(10ms deadline 窗口 × Shell 段耗时贴边) | Done | 已修(2026-12-21): 注入 fake_clock 事件驱动替换 10ms 墙钟竞态(确认 Shell 段进入后 advance 过 deadline 再放闸); 去向 [26-12-21-1856](../issues/26-12-21-1856-test-test-open-path-isolated-deadline-flaky.html); 验证单文件连跑 9 次全绿 + test.full 全绿 | 2026-12-21 |
| `tests/kb/test_kb_pit_index.py::test_full_rebuild_under_two_seconds` —— 2026-12-22 批 5b76c76c 提交闸门 test.full(collect 轮, xdist -n8 + coverage 插桩)多次红: 真仓 859 条全量重建 3 次 min 12~15s > 插桩预算 8s; 单跑/无插桩约 1.3s/次绿; 根因: 插桩预算 8s 在满负载并发闸门下低于噪声底(历史记录曾 6.2s 抖动) | time(边界/粒度)(插桩预算 × 满负载并发闸门) | Done | 已修(2026-12-22): 插桩预算由固定 8000ms 改按真仓现算条目数线性归一 25ms/条(859 条→21475ms, 噪声底 12~15s 上留约 40% 余量, 量级回归照拦), 无插桩 2s 真判据不动, 不 skip; 验证 test.perf + 8 路并发插桩 8/8 PASS | 2026-12-22 |
| `.commands/my-commit-flow/scripts/test_pipeline.py::RunGatesTest::test_timeout_is_failure` + `SmokeSafetyTest::test_safety_filter_drops_parameterless_action_scripts` —— 2026-12-22 批 5b76c76c 提交闸门 test.pkg.scoped 并集跑多次红: 超时杀进程后临时目录清理 `PermissionError: [WinError 32]`(另一个程序正在使用此文件), 单跑/空载整包 465 passed 绿; 根因: Windows 进程被杀后 cwd/句柄释放延迟 × 高负载下 taskkill 收尸慢 | platform(Windows 进程收尸/句柄释放延迟 × 高负载) | Done | 已修(2026-12-22): 新增 _cleanup_temp 退避重试 PermissionError(30s 上限, 耗尽照抛; 5s 在 2026-12-22 提交闸门满载杀进程收尸下仍不足)供 RunGatesTest.tearDown 与 SmokeSafetyTest 局部 try/finally 复用; 分片 probe 改 .tmp + os.replace 原子落定并有界轮询等 ran 个文件齐, 断言强度不变; 验证整文件 3 轮 + test.pkg.scoped 311 passed | 2026-12-22 |
| `tests/unit/test_web_keys.py::test_drain_web_commands_bulk_skip_check_gated` —— 2026-12-22 批 5b76c76c 提交闸门 test.full 偶红: `KeyError: 'bg2'`(consume_commands 后 results 无该条), 单跑 1 passed(0.30s); 归因(2026-12-22): 与 aggregated 同族 = `drive_skip` 5s 墙钟超时返回 False 且调用点忽略返回值, 回执未写即读 results → 误导性 KeyError | time(边界/粒度)(drive_skip 墙钟窗口 × 满负载插桩, 返回值被忽略) | Done | 已修(2026-12-22): helpers.drive_skip 15s + 有界连续推进, 本用例补 `assert drive_skip(...)`; 验证 5 轮相关三文件 61 passed + test.full 全绿 | 2026-12-22 |
| `tests/unit/test_web_keys.py::test_drain_web_commands_bulk_skip_check_aggregated` —— 2026-12-22 另一 clone 提交闸门 test.full 偶红(1 failed / 8126 passed), 单跑 + 连跑 5/5 绿; 归因: 与 gated 同族 —— `drive_skip` 5s 真实墙钟窗口在满负载 xdist -n8 + coverage 插桩下被相位内 state.barrier 落盘/.torrent 备份写盘/退避推过, 返回 False 而调用点忽略, 回执未写即读 `results["bs1"]` | time(边界/粒度)(drive_skip 墙钟窗口 × 满负载插桩, 返回值被忽略) | Done | 已修(2026-12-22): 同 gated 一并修 helpers.drive_skip(timeout 5→15s, 每拍有界连续 pump advance_due 减调度放大) + 本文件 3 处补 `assert drive_skip(...)` 让超时显式报错而非 KeyError; 验证 5 轮 61 passed + timing 守阵 17 passed + test.full 8145 passed/0 failed | 2026-12-22 |
| `tests/unit/test_qbmanager_w6.py::test_w6_next_flush_at_respects_save_interval` —— 2026-12-22 涉码轮 test.full(8144 passed/1 failed/10 skipped)偶红 1 次: `next_flush_at` 比断言内 `time.time()+25` 少 10.2s(run() 取时到断言间高负载耗时 >10s 的真钟双读), 单跑 22 passed; 与本批改动无因果(fake_clock 函数级自动复位, 失败值为真钟) | time(边界/粒度)(真实时钟双读 × 满负载并发闸门) | Open | 留观察: 周巡检/后续闸门再冒头时采样归因再修(retry 不是修复); 同族可改假钟单点取时 | 2026-12-22 |
| `.commands/host/scripts/test_host_queue.py::CancelRunningJobTest::test_cancel_running_concurrent_repeated` —— 2026-12-23 ship.commit(13be76cf 前)test.commands 闸门偶红: 5 并发 cancel 结果 `[True, True, True, False, True]` 有 1 个 False(期望全 True), 单跑与重跑闸门均绿; 2026-12-24 ship.commit(6b2d6038 前)test.commands 闸门再次冒头: 5 并发 cancel 结果 `[True, False, False, True, True]` 有 2 个 False(期望全 True), 单跑/重跑闸门均绿; 两次均与本批改动无因果(未触 host_queue) | 并发/竞态(并发 cancel 终态同步确认) | Open | 留观察: 已两次冒头, 后续闸门再冒头时采样归因再修(retry 不是修复); 同族对照 test_host_queue 并发重复 cancel 用例; 首次冒头 2026-12-23 host.status 签名修复批提交闸门 | 2026-12-23 |
| `.commands/host/scripts/test_host_integration.py::RealPipeIntegrationTest::test_detach_returns_running_immediately` —— 同一轮 2026-12-23 ship.commit test.commands 闸门 FAILED 且 teardown ERROR, 单跑 1 passed(2.38s) 与重跑闸门全绿; 日志只留末 20 行未含 traceback, 根因待采样归因, 先按命名管道/高负载时序候选登记; 与本批改动无因果(未触真管道集成用例) | 待采样归因(命名管道/时序候选) | Open | 留观察: 周巡检/后续闸门再冒头时保留完整 traceback 采样归因再修(retry 不是修复); 首次冒头 2026-12-23 host.status 签名修复批提交闸门 | 2026-12-23 |
| `tests/unit/test_qbmanager_w6.py::test_w6_truth_pending_drives_retry_arc` —— 2026-12-24 批 kb-ref-add-task-yaml-invalid 收尾 test.full(collect 轮, 1 failed / 8176 passed / 10 skipped)偶红: `tick_calls == []`(1.8s 墙钟 timer 置停后主循环一拍未跑即退出), 单文件复跑 22 passed; 与本批改动无因果(未触 qbmanager/主循环); 同文件已有 Open 墙钟 flake test_w6_next_flush_at_respects_save_interval | time(边界/粒度)(1.8s 停止 timer × 高负载首拍延迟) | Open | 留观察: 周巡检/后续闸门再冒头时采样归因再修(retry 不是修复); 同族可改假钟/事件驱动替代 1.8s 固定墙钟; 首次冒头 2026-12-24 收尾 test.full | 2026-12-24 |

> 已外迁: 近期 flaky 案例登记行(2026-11-15 ~ 11-18, 5 条) → [attachments/flaky-ledger-cases-archive.md](attachments/flaky-ledger-cases-archive.md)(2026-11-22 cap 清零)
> 已外迁: 2026-11-05 ~ 11-11 已结登记行(9 条) → [attachments/flaky-ledger-cases-archive.md](attachments/flaky-ledger-cases-archive.md)(2026-12-06 cap 清理; Open 行留主档)
> 已外迁: 2026-11-12 ~ 11-15 已结登记行(4 条) → [attachments/flaky-ledger-cases-archive.md](attachments/flaky-ledger-cases-archive.md)(2026-12-15 cap 清理; Open 行留主档)
> 已外迁: 2026-11-05 ~ 12-19 已结登记行(10 条) → [attachments/flaky-ledger-cases-archive.md](attachments/flaky-ledger-cases-archive.md)(2026-12-25 cap 清理; Open 行留主档)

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
