# 日志断言的自足采集

> 摘要: caplog 与全局日志状态是跨测试共享的 —— 断言日志要挂模块 logger 自建 handler + 显式 setLevel, 不碰 caplog。
> 触发: caplog, 日志断言, 日志级别, root handlers, root level, xdist, 偶发, CI 红, setup_logging, make_manager

**Refs:** memory-bank/tasks/26-10-05-0111-test-log-capture-helper.md,memory-bank/tasks/26-10-22-0429-test-log-capture-dup.md

### caplog 挂在 root 上、依赖全局日志状态 ⇒ 断言偶发落空或恒空

- **触发**: 用 `caplog`(或任何依赖 root 传播的采集)断言 `auto_qb.*` 的日志级别 / 内容。
- **判别**: 三层伤害面: ① `make_manager` / `setup_logging` 的 `root.handlers.clear()` 把 pytest
  挂在 root 上的采集 handler 一并清掉 ⇒ "日志断言恒空"(不是没打日志); fixture 里建 manager 没事
  (call 阶段重挂), 用例体内建中招。② root 出厂 level=WARNING, logger 未显式设级时 INFO 调用被拦成
  no-op —— 挂在模块 logger 上的 handler 也收不到("WEB UI 已启动"测试单跑必挂、全量靠别的测试
  泄漏的 root level 才过)。③ xdist(-n4)动态调度下同 worker 邻居每次不同, 以上状态被邻居改变就
  **偶发落空**(CI 实测 2026-09-27: 噪音日志测试抓 0 条, py3.12/3.13 都见, 本地难复现)。
- **处置**: 挂**模块 logger** 自建 handler + **显式 setLevel** + `finally` 恢复原 level 与 handlers
  —— 对 root 级别 / handlers / 传播链全部免疫。统一实现已落 `tests/unit/helpers.py::capture_logs`
  (issue 26-10-04-2311 认领轮 2026-10-05: `.records/.messages/.text` 三视图 + 关 propagate 不污染输出),
  **新用例一律用它, 别再手写局部捕获器**; 守阵 `test_logging.py::test_capture_logs_survives_qbmanager_setup_logging`
  (对照断言钉死 caplog 恒空的坑存在性, 前提失效即红提示重评范式)。不要因此放弃日志断言 —— 日志级别即通知语义。
  - **2026-10-22 清偿(issue 26-10-21-0502)**: 历史 7 份局部副本(helpers/webui_helpers/hr_service/hr_worker/
    modules_p6/speed_curve/traffic_sample)已全部删除并改调 `capture_logs`, 全仓再无第二份模块 logger 采集器;
    `test_tray._capture_on_module_logger` 是"包装调用方自备 handler"的另一语义, 不在收敛面。
- **复发**: 3(原记于 stubs-sim「make_manager 清 root handlers」条, 2026-09-27 外迁至此; 2026-10-01 W2 issue
  清偿轮两个独立认领子智能体先后撞同一坑, 均改临时 handler 直挂模块 logger 才断言到; 2026-11-01
  test_locking.py::test_release_file_lock_none_and_failure_logger 手写局部捕获器未显式 setLevel ——
  单跑/净树恒挂, 全量靠邻居泄漏的 root level 偶发绿, xdist 邻居不定后在本轮全量也红)。
  为什么没命中(首次): 旧判别只写"用例体内建 manager"这层, 没料到 root level 与 xdist 两个更底层的伤害面;
  为什么没命中(二次): 认领轮按 issue 档案直接动码, 没走「动代码前先读 pitfalls/testing/ 索引」的路由。
  为什么没命中(三次): issue 26-10-11-0240 认领轮新增用例没走「新用例一律 capture_logs」的处置口径,
  手写捕获器漏 setLevel; 「上一轮全量绿」造成了测试本身没问题的错觉, 直到下一轮换邻居才暴露。
- ⚠ **同症状异因(2026-10-12 补)**: 断言 `any(...)` 为 False 还有**第二种根因** —— 不是 caplog 没采到, 而是**生产代码压根没打那条日志**(如节流哨兵把首次告警吞了)。判别: 用 `capture_logs` / 直连 `logging.basicConfig` 复跑仍是空 ⇒ 问题在日志**产生侧**而非**采集侧** ⇒ 见 [monotonic-warn-sentinel.md](monotonic-warn-sentinel.md)(本机绿、CI 全新 VM 红那一类)。
