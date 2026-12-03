# 日志断言的自足采集

> 摘要: caplog 与全局日志状态是跨测试共享的 —— 断言日志要挂模块 logger 自建 handler + 显式 setLevel, 不碰 caplog。
> 触发: caplog, 日志断言, 日志级别, root handlers, root level, xdist, 偶发, CI 红, setup_logging, make_manager

**Refs:** memory-bank/tasks/26-10-05-0111-test-log-capture-helper.md,memory-bank/tasks/26-10-22-0429-test-log-capture-dup.md

> 已外迁: caplog 挂在 root 的三层伤害面(handler 被清 / root level 拦 INFO / xdist 邻居改状态)、capture_logs 单点处置、2026-10-22 局部副本清偿与三次复发史 —— 详细步骤与实测证据见 [attachments/log-capture-caplog-history.md](attachments/log-capture-caplog-history.md)(26-12-03 P1 守阵外迁)

- ⚠ **同症状异因(2026-10-12 补)**: 断言 `any(...)` 为 False 还有**第二种根因** —— 不是 caplog 没采到, 而是**生产代码压根没打那条日志**(如节流哨兵把首次告警吞了)。判别: 用 `capture_logs` / 直连 `logging.basicConfig` 复跑仍是空 ⇒ 问题在日志**产生侧**而非**采集侧** ⇒ 见 [monotonic-warn-sentinel.md](monotonic-warn-sentinel.md)(本机绿、CI 全新 VM 红那一类)。

> **未闭环(26-12-03, D16)**: 生产 `setup_logging` 清 root handlers 的裁定是否推翻, 仍在 [issue 26-12-03-1309](../../issues/26-12-03-1309-question-setup-logging-handler-clear-recheck.html) 待拍板 —— 本档不视为已解决; P1 守阵只覆盖测试侧采集, 不动生产日志语义。
