# 7091 passed + 7 skipped —— kb.nav 客户端断连静默收敛

> 摘要: kb.nav 客户端断连静默收敛
> 基线时间: 2026-11-28 22:35

## 验收数字

`commands run test.full` [ok] 472.5s = **7091 passed, 7 skipped, 1 warning in 470.49s (0:07:50)**; TOTAL 31666 / 31666 / 0%。

定向服务层测试全绿；网络异常核心守阵单独复跑全绿。代码评审两轮：首轮 1 条 minor 补齐非网络 OSError 负向守阵，复评与接缝终审均零发现。Linux 全量唯一失败为既有 `test_sidefx_ram_scratch_allowed_and_outside` 在 Linux 下不识别 `Z:/R`，与本轮改动无关。

## 本改动面

- `.agents/skills/memory-bank/scripts/nav_server.py`：统一识别客户端断连；响应写入、POST 请求体读取与 `NavServer.handle_error` 三处将网络异常降级为单行非故障日志并关链，非网络异常继续上抛。
- `tests/unit/test_kb_nav_server.py`：覆盖响应写入/请求体读取的断连静默处理、非网络 `OSError` 原样抛出、服务层网络异常过滤与程序异常不吞。
